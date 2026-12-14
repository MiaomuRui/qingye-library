/* 以北京时间划分自然日，DATETIME 按 UTC 读写。 */
CREATE OR REPLACE VIEW v_book_inventory AS
SELECT b.id book_id,b.name,COUNT(IF(c.status<>'RETIRED',1,NULL)) total_copies,
 COUNT(IF(c.status='AVAILABLE',1,NULL)) available_copies,COUNT(IF(c.status='LOANED',1,NULL)) loaned_copies,
 COUNT(IF(c.status='HELD',1,NULL)) held_copies
FROM books b LEFT JOIN book_copies c ON c.book_id=b.id WHERE b.archived_at IS NULL GROUP BY b.id,b.name
-- next
CREATE OR REPLACE VIEW v_current_loans AS
SELECT l.id,l.user_id,u.card_no,u.name reader,l.copy_id,c.barcode,b.id book_id,b.name,l.borrowed_at,l.due_date,l.renew_count,l.policy_id
FROM loans l JOIN users u ON u.id=l.user_id JOIN book_copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id
WHERE l.returned_at IS NULL
-- next
CREATE OR REPLACE VIEW v_overdue_loans AS
SELECT l.*,DATEDIFF(DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR),l.due_date) overdue_days,
 LEAST(p.fine_cap,p.fine_per_day*DATEDIFF(DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR),l.due_date)) estimated
FROM v_current_loans l JOIN loan_policies p ON p.id=l.policy_id WHERE l.due_date<DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)
-- next
CREATE OR REPLACE VIEW v_popular_books AS
SELECT DATE(l.borrowed_at+INTERVAL 8 HOUR) issue_date,c.book_id,COUNT(*) issue_count
FROM loans l JOIN book_copies c ON c.id=l.copy_id GROUP BY issue_date,c.book_id
-- next
CREATE OR REPLACE VIEW v_reader_statistics AS
SELECT u.id user_id,u.name,u.card_no,u.status,COUNT(l.id) issue_count,COUNT(l.active_copy_id) active_count,
 COUNT(IF(l.returned_at IS NULL AND l.due_date<DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR),1,NULL)) overdue_count,
 MAX(l.borrowed_at) last_borrowed_at FROM users u LEFT JOIN loans l ON l.user_id=u.id GROUP BY u.id,u.name,u.card_no,u.status
-- next
CREATE OR REPLACE VIEW v_monthly_statistics AS
SELECT month_key,SUM(issues) issues,SUM(back_count) returns_count,SUM(readers) readers,SUM(assessed) assessed,SUM(received) received
FROM (
 SELECT DATE_FORMAT(borrowed_at+INTERVAL 8 HOUR,'%Y-%m') month_key,COUNT(*) issues,0 back_count,0 readers,0 assessed,0 received FROM loans GROUP BY 1
 UNION ALL SELECT DATE_FORMAT(returned_at+INTERVAL 8 HOUR,'%Y-%m'),0,COUNT(*),0,0,0 FROM loans WHERE returned_at IS NOT NULL GROUP BY 1
 UNION ALL SELECT DATE_FORMAT(created_at+INTERVAL 8 HOUR,'%Y-%m'),0,0,COUNT(*),0,0 FROM users WHERE role='reader' AND created_at IS NOT NULL GROUP BY 1
 UNION ALL SELECT DATE_FORMAT(assessed_at+INTERVAL 8 HOUR,'%Y-%m'),0,0,0,SUM(amount),0 FROM fines GROUP BY 1
 UNION ALL SELECT DATE_FORMAT(paid_at+INTERVAL 8 HOUR,'%Y-%m'),0,0,0,0,SUM(amount) FROM fines WHERE paid_at IS NOT NULL GROUP BY 1
) monthly GROUP BY month_key
-- next
DROP TRIGGER IF EXISTS trg_book_update_log
-- next
CREATE TRIGGER trg_book_update_log AFTER UPDATE ON books FOR EACH ROW
BEGIN
 IF NOT (OLD.name<=>NEW.name AND OLD.category_id<=>NEW.category_id AND OLD.published<=>NEW.published AND OLD.archived_at<=>NEW.archived_at AND OLD.file_hash<=>NEW.file_hash) THEN
 INSERT INTO operation_logs(actor_id,actor_kind,action,entity_type,entity_id,before_data,after_data,request_id,created_at)
 VALUES(@actor_id,IF(@actor_id IS NULL,'SYSTEM','USER'),'BOOK_CHANGED','books',NEW.id,
 JSON_OBJECT('name',OLD.name,'category',OLD.category_id,'published',OLD.published,'archived',OLD.archived_at,'hash',OLD.file_hash),
 JSON_OBJECT('name',NEW.name,'category',NEW.category_id,'published',NEW.published,'archived',NEW.archived_at,'hash',NEW.file_hash),COALESCE(@request_id,UUID()),UTC_TIMESTAMP(6));
 END IF;
END
-- next
DROP TRIGGER IF EXISTS trg_copy_status_log
-- next
CREATE TRIGGER trg_copy_status_log AFTER UPDATE ON book_copies FOR EACH ROW
BEGIN
 IF OLD.status<>NEW.status THEN
 INSERT INTO operation_logs(actor_id,actor_kind,action,entity_type,entity_id,before_data,after_data,request_id,created_at)
 VALUES(@actor_id,IF(@actor_id IS NULL,'SYSTEM','USER'),'COPY_STATUS_CHANGED','book_copies',NEW.id,JSON_OBJECT('status',OLD.status),JSON_OBJECT('status',NEW.status),COALESCE(@request_id,UUID()),UTC_TIMESTAMP(6));
 END IF;
END
-- next
DROP TRIGGER IF EXISTS trg_user_status_log
-- next
CREATE TRIGGER trg_user_status_log AFTER UPDATE ON users FOR EACH ROW
BEGIN
 IF OLD.role<>NEW.role OR OLD.status<>NEW.status THEN
 INSERT INTO operation_logs(actor_id,actor_kind,action,entity_type,entity_id,before_data,after_data,request_id,created_at)
 VALUES(@actor_id,IF(@actor_id IS NULL,'SYSTEM','USER'),'USER_CHANGED','users',NEW.id,JSON_OBJECT('role',OLD.role,'status',OLD.status),JSON_OBJECT('role',NEW.role,'status',NEW.status),COALESCE(@request_id,UUID()),UTC_TIMESTAMP(6));
 END IF;
END
-- next
DROP TRIGGER IF EXISTS trg_fine_payment_log
-- next
CREATE TRIGGER trg_fine_payment_log AFTER UPDATE ON fines FOR EACH ROW
BEGIN
 IF OLD.paid_at IS NULL AND NEW.paid_at IS NOT NULL THEN
 INSERT INTO operation_logs(actor_id,actor_kind,action,entity_type,entity_id,after_data,request_id,created_at)
 VALUES(@actor_id,IF(@actor_id IS NULL,'SYSTEM','USER'),'FINE_PAID','fines',NEW.id,JSON_OBJECT('amount',NEW.amount,'receipt',NEW.receipt_no),COALESCE(@request_id,UUID()),UTC_TIMESTAMP(6));
 END IF;
END
-- next
DROP EVENT IF EXISTS ev_expire_holds
-- next
CREATE EVENT ev_expire_holds ON SCHEDULE EVERY 1 MINUTE DO
BEGIN
 DECLARE bid INT;
 DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;
 SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;
 expire_loop: LOOP
  START TRANSACTION;
  SET bid=(SELECT book_id FROM reservations WHERE status='HELD' AND expires_at<=UTC_TIMESTAMP(6) ORDER BY expires_at LIMIT 1);
  IF bid IS NULL THEN COMMIT; LEAVE expire_loop; END IF;
  SET @request_id=UUID();
  CALL sp_expire_reservations(bid);
  COMMIT;
 END LOOP;
END
-- next
DROP EVENT IF EXISTS ev_due_reminder
-- next
CREATE EVENT ev_due_reminder ON SCHEDULE EVERY 1 DAY STARTS CURRENT_DATE+INTERVAL 8 HOUR DO
 INSERT INTO notifications(user_id,kind,body,dedupe_key,created_at)
 SELECT user_id,'DUE',CONCAT('《',name,'》将于 ',due_date,' 到期。'),CONCAT('due-',id,'-',due_date),UTC_TIMESTAMP(6)
 FROM v_current_loans WHERE due_date=CURRENT_DATE+INTERVAL 3 DAY ON DUPLICATE KEY UPDATE dedupe_key=notifications.dedupe_key
-- next
DROP EVENT IF EXISTS ev_overdue_reminder
-- next
CREATE EVENT ev_overdue_reminder ON SCHEDULE EVERY 1 DAY STARTS CURRENT_DATE+INTERVAL 9 HOUR DO
 INSERT INTO notifications(user_id,kind,body,dedupe_key,created_at)
 SELECT user_id,'OVERDUE',CONCAT('《',name,'》已逾期 ',overdue_days,' 天，请尽快归还。'),CONCAT('overdue-',id,'-',CURRENT_DATE),UTC_TIMESTAMP(6)
 FROM v_overdue_loans WHERE 1 ON DUPLICATE KEY UPDATE dedupe_key=notifications.dedupe_key
