/* 业务调用方控制事务。所有副本操作先以书目为单位串行，再锁定读者。 */
DROP FUNCTION IF EXISTS fn_overdue_days
-- next
CREATE FUNCTION fn_overdue_days(due DATE, settled DATE) RETURNS INT DETERMINISTIC NO SQL
RETURN GREATEST(DATEDIFF(settled,due),0)
-- next
DROP FUNCTION IF EXISTS fn_calculate_fine
-- next
CREATE FUNCTION fn_calculate_fine(days_late INT, rate DECIMAL(8,2), cap DECIMAL(8,2)) RETURNS DECIMAL(10,2) DETERMINISTIC NO SQL
RETURN LEAST(GREATEST(days_late,0)*rate,cap)
-- next
DROP PROCEDURE IF EXISTS sp_expire_reservations
-- next
/* 为指定书目清理超时留书，并依次将空闲副本分给等待中的读者。 */
CREATE PROCEDURE sp_expire_reservations(IN bid INT)
BEGIN
 DECLARE rid, cid BIGINT;
 DECLARE uid, hours_held INT;
 DECLARE title_text VARCHAR(100);
 DECLARE clock_at DATETIME(6);
 SELECT name INTO title_text FROM books WHERE id=bid FOR UPDATE;
 SET clock_at=UTC_TIMESTAMP(6);
 UPDATE book_copies c JOIN reservations r ON r.held_copy_id=c.id
 SET c.status='AVAILABLE' WHERE c.book_id=bid AND c.status='HELD' AND r.expires_at<=clock_at;
 UPDATE reservations SET status='EXPIRED',closed_at=clock_at
 WHERE book_id=bid AND status='HELD' AND expires_at<=clock_at;
 SELECT hold_hours INTO hours_held FROM loan_policies WHERE effective_at<=clock_at ORDER BY effective_at DESC LIMIT 1;
 assign_loop: LOOP
  SET cid=(SELECT id FROM book_copies WHERE book_id=bid AND status='AVAILABLE' ORDER BY id LIMIT 1 FOR UPDATE);
  IF cid IS NULL THEN LEAVE assign_loop; END IF;
  SET rid=(SELECT id FROM reservations WHERE book_id=bid AND status='WAITING' ORDER BY requested_at,id LIMIT 1 FOR UPDATE);
  IF rid IS NULL THEN LEAVE assign_loop; END IF;
  SELECT user_id INTO uid FROM reservations WHERE id=rid;
  IF NOT EXISTS(SELECT 1 FROM users WHERE id=uid AND status='ACTIVE') THEN
   UPDATE reservations SET status='CANCELLED',closed_at=clock_at WHERE id=rid;
   ITERATE assign_loop;
  END IF;
  UPDATE reservations SET status='HELD',copy_id=cid,held_at=clock_at,expires_at=clock_at+INTERVAL hours_held HOUR WHERE id=rid;
  UPDATE book_copies SET status='HELD' WHERE id=cid;
  INSERT INTO notifications(user_id,kind,body,dedupe_key,created_at)
   VALUES(uid,'HOLD',CONCAT('《',title_text,'》已到馆，请在 ',hours_held,' 小时内凭借阅证取书。'),CONCAT('hold-',rid),clock_at);
 END LOOP;
END
-- next
DROP PROCEDURE IF EXISTS sp_borrow_book
-- next
/* 读者、馆藏、经办人和请求号共同标识一次借出。 */
CREATE PROCEDURE sp_borrow_book(IN uid INT, IN cid BIGINT, IN staff INT, IN req CHAR(36))
proc: BEGIN
 DECLARE bid,pol,quota,days_allowed,locked_id INT;
 DECLARE copy_state,user_state VARCHAR(16);
 DECLARE now_at DATETIME(6);
 DECLARE today DATE;
 SET bid=(SELECT book_id FROM book_copies WHERE id=cid);
 SELECT id INTO locked_id FROM books WHERE id=bid AND published=1 AND archived_at IS NULL FOR UPDATE;
 IF locked_id IS NULL THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='BOOK_UNAVAILABLE'; END IF;
 SELECT status INTO user_state FROM users WHERE id=uid FOR UPDATE;
 IF user_state IS NULL OR user_state<>'ACTIVE' THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='READER_INACTIVE'; END IF;
 IF EXISTS(SELECT 1 FROM loans WHERE request_id=req) THEN
  IF EXISTS(SELECT 1 FROM loans WHERE request_id=req AND user_id=uid AND copy_id=cid AND issued_by=staff) THEN LEAVE proc; END IF;
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='REQUEST_CONFLICT';
 END IF;
 CALL sp_expire_reservations(bid);
 SELECT status INTO copy_state FROM book_copies WHERE id=cid FOR UPDATE;
 SET now_at=UTC_TIMESTAMP(6),today=DATE(now_at+INTERVAL 8 HOUR);
 IF copy_state='HELD' THEN
  IF NOT EXISTS(SELECT 1 FROM reservations WHERE held_copy_id=cid AND user_id=uid AND expires_at>now_at)
  THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='RESERVED_FOR_OTHER'; END IF;
 ELSEIF copy_state<>'AVAILABLE' THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='COPY_UNAVAILABLE';
 END IF;
 IF EXISTS(SELECT 1 FROM reservations WHERE book_id=bid AND active_user_id=uid AND NOT (copy_id <=> cid))
 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='USE_HELD_COPY'; END IF;
 SELECT id,max_loans,loan_days INTO pol,quota,days_allowed FROM loan_policies WHERE effective_at<=now_at ORDER BY effective_at DESC LIMIT 1;
 IF (SELECT COUNT(*) FROM loans WHERE user_id=uid AND returned_at IS NULL)>=quota THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='LOAN_LIMIT'; END IF;
 IF EXISTS(SELECT 1 FROM loans WHERE user_id=uid AND returned_at IS NULL AND due_date<today) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='OVERDUE'; END IF;
 IF EXISTS(SELECT 1 FROM loans l JOIN book_copies c ON c.id=l.copy_id WHERE l.user_id=uid AND l.returned_at IS NULL AND c.book_id=bid)
 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='DUPLICATE_TITLE'; END IF;
 UPDATE reservations SET status='FULFILLED',closed_at=now_at WHERE held_copy_id=cid AND user_id=uid;
 INSERT INTO loans(user_id,copy_id,policy_id,borrowed_at,due_date,issued_by,request_id) VALUES(uid,cid,pol,now_at,today+INTERVAL days_allowed DAY,staff,req);
 UPDATE book_copies SET status='LOANED' WHERE id=cid;
END
-- next
DROP PROCEDURE IF EXISTS sp_return_book
-- next
/* 根据原借阅编号、扫描的副本与经办人结算，避免重复还书。 */
CREATE PROCEDURE sp_return_book(IN lid BIGINT, IN cid BIGINT, IN staff INT)
BEGIN
 DECLARE bid,uid,locked_id,days_late INT;
 DECLARE amount_due DECIMAL(10,2);
 DECLARE now_at DATETIME(6);
 SELECT book_id INTO bid FROM book_copies WHERE id=cid;
 SELECT id INTO locked_id FROM books WHERE id=bid FOR UPDATE;
 SET uid=(SELECT user_id FROM loans WHERE id=lid AND copy_id=cid AND returned_at IS NULL);
 IF uid IS NULL THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='LOAN_CLOSED'; END IF;
 SELECT id INTO locked_id FROM users WHERE id=uid FOR UPDATE;
 SET now_at=UTC_TIMESTAMP(6);
 SELECT fn_overdue_days(l.due_date,DATE(now_at+INTERVAL 8 HOUR)) INTO days_late FROM loans l WHERE l.id=lid FOR UPDATE;
 SELECT fn_calculate_fine(days_late,p.fine_per_day,p.fine_cap) INTO amount_due FROM loan_policies p JOIN loans l ON l.policy_id=p.id WHERE l.id=lid;
 UPDATE loans SET returned_at=now_at,returned_by=staff WHERE id=lid AND returned_at IS NULL;
 IF ROW_COUNT()<>1 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='LOAN_CLOSED'; END IF;
 UPDATE book_copies SET status='AVAILABLE' WHERE id=cid AND status='LOANED';
 IF ROW_COUNT()<>1 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='COPY_UNAVAILABLE'; END IF;
 IF amount_due>0 THEN
  INSERT INTO fines(loan_id,overdue_days,amount,assessed_at) VALUES(lid,days_late,amount_due,now_at);
  INSERT INTO notifications(user_id,kind,body,dedupe_key,created_at) VALUES(uid,'FINE',CONCAT('本次归还逾期 ',days_late,' 天，待缴 ',amount_due,' 元。'),CONCAT('fine-',lid),now_at);
 END IF;
 CALL sp_expire_reservations(bid);
END
-- next
DROP PROCEDURE IF EXISTS sp_renew_book
-- next
/* 仅续借 uid 本人的 lid，沿用借出时的规则版本。 */
CREATE PROCEDURE sp_renew_book(IN lid BIGINT, IN uid INT)
BEGIN
 DECLARE bid,locked_id INT;
 SET bid=(SELECT c.book_id FROM loans l JOIN book_copies c ON c.id=l.copy_id WHERE l.id=lid AND l.user_id=uid AND l.returned_at IS NULL);
 IF bid IS NULL THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='LOAN_CLOSED'; END IF;
 SELECT id INTO locked_id FROM books WHERE id=bid FOR UPDATE;
 SELECT id INTO locked_id FROM users WHERE id=uid FOR UPDATE;
 IF EXISTS(SELECT 1 FROM loans WHERE user_id=uid AND returned_at IS NULL AND due_date<DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='OVERDUE'; END IF;
 IF EXISTS(SELECT 1 FROM reservations WHERE book_id=bid AND user_id<>uid AND (status='WAITING' OR (status='HELD' AND expires_at>UTC_TIMESTAMP(6)))) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='OTHER_WAITING'; END IF;
 UPDATE loans l JOIN loan_policies p ON l.policy_id=p.id SET l.renew_count=l.renew_count+1,l.renewed_at=UTC_TIMESTAMP(6),l.due_date=DATE_ADD(l.due_date,INTERVAL p.renew_days DAY)
 WHERE l.id=lid AND l.returned_at IS NULL AND l.renew_count<p.max_renewals;
 IF ROW_COUNT()<>1 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='RENEW_LIMIT'; END IF;
END
-- next
DROP PROCEDURE IF EXISTS sp_reserve_book
-- next
/* rid 为空时按书目排队，否则取消本人对应的预约并释放副本。 */
CREATE PROCEDURE sp_reserve_book(IN uid INT,IN bid INT,IN rid BIGINT)
BEGIN
 DECLARE locked_id INT;
 DECLARE cid BIGINT;
 SELECT id INTO locked_id FROM books WHERE id=bid AND published=1 AND archived_at IS NULL FOR UPDATE;
 IF locked_id IS NULL THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='BOOK_UNAVAILABLE'; END IF;
 SELECT id INTO locked_id FROM users WHERE id=uid FOR UPDATE;
 CALL sp_expire_reservations(bid);
 IF rid IS NOT NULL THEN
  SET cid=(SELECT copy_id FROM reservations WHERE id=rid AND user_id=uid AND book_id=bid AND status='HELD');
  UPDATE reservations SET status='CANCELLED',closed_at=UTC_TIMESTAMP(6) WHERE id=rid AND user_id=uid AND book_id=bid AND status IN ('WAITING','HELD');
  IF ROW_COUNT()<>1 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='RESERVATION_CLOSED'; END IF;
  UPDATE book_copies SET status='AVAILABLE' WHERE id=cid AND status='HELD';
  CALL sp_expire_reservations(bid);
 ELSE
  IF EXISTS(SELECT 1 FROM book_copies WHERE book_id=bid AND status='AVAILABLE') THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='IN_STOCK'; END IF;
  IF NOT EXISTS(SELECT 1 FROM book_copies WHERE book_id=bid AND status IN ('HELD','LOANED')) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='NO_COPIES'; END IF;
  IF EXISTS(SELECT 1 FROM reservations WHERE book_id=bid AND active_user_id=uid) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='ALREADY_RESERVED'; END IF;
  IF EXISTS(SELECT 1 FROM loans l JOIN book_copies c ON l.copy_id=c.id WHERE c.book_id=bid AND l.user_id=uid AND l.returned_at IS NULL) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='DUPLICATE_TITLE'; END IF;
  INSERT INTO reservations(book_id,user_id,requested_at) VALUES(bid,uid,UTC_TIMESTAMP(6));
 END IF;
END
