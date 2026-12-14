/* 新增十二张业务表。旧表升级见 v02_schema.py。 */
CREATE TABLE IF NOT EXISTS categories(
 id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(40) NOT NULL UNIQUE, enabled BOOLEAN NOT NULL DEFAULT 1
) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
-- next
CREATE TABLE IF NOT EXISTS authors(
 id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100) NOT NULL, note VARCHAR(255), KEY ix_author_name(name)
) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
-- next
CREATE TABLE IF NOT EXISTS book_authors(
 book_id INT NOT NULL, author_id INT NOT NULL, author_order SMALLINT NOT NULL CHECK(author_order>0),
 PRIMARY KEY(book_id,author_id), UNIQUE(book_id,author_order), FOREIGN KEY(book_id) REFERENCES books(id) ON DELETE CASCADE,
 FOREIGN KEY(author_id) REFERENCES authors(id)
) ENGINE=InnoDB
-- next
CREATE TABLE IF NOT EXISTS book_copies(
 id BIGINT AUTO_INCREMENT PRIMARY KEY, book_id INT NOT NULL, barcode VARCHAR(32) NOT NULL UNIQUE,
 location VARCHAR(80) NOT NULL, status VARCHAR(16) NOT NULL DEFAULT 'AVAILABLE', acquired_at DATETIME(6) NOT NULL,
 retired_at DATETIME(6), FOREIGN KEY(book_id) REFERENCES books(id), KEY ix_stock(book_id,status,id),
 CHECK(status IN ('AVAILABLE','LOANED','HELD','REPAIR','LOST','RETIRED'))
) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
-- next
CREATE TABLE IF NOT EXISTS loan_policies(
 id INT AUTO_INCREMENT PRIMARY KEY, effective_at DATETIME(6) NOT NULL UNIQUE,
 max_loans SMALLINT NOT NULL DEFAULT 5 CHECK(max_loans>0), loan_days SMALLINT NOT NULL DEFAULT 30 CHECK(loan_days>0),
 max_renewals SMALLINT NOT NULL DEFAULT 1 CHECK(max_renewals>=0), renew_days SMALLINT NOT NULL DEFAULT 15 CHECK(renew_days>0),
 hold_hours SMALLINT NOT NULL DEFAULT 48 CHECK(hold_hours>0), fine_per_day DECIMAL(8,2) NOT NULL DEFAULT 0.50 CHECK(fine_per_day>=0),
 fine_cap DECIMAL(8,2) NOT NULL DEFAULT 20 CHECK(fine_cap>=0)
) ENGINE=InnoDB
-- next
CREATE TABLE IF NOT EXISTS loans(
 id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id INT NOT NULL, copy_id BIGINT NOT NULL, policy_id INT NOT NULL,
 borrowed_at DATETIME(6) NOT NULL, due_date DATE NOT NULL, renew_count SMALLINT NOT NULL DEFAULT 0 CHECK(renew_count>=0),
 renewed_at DATETIME(6), returned_at DATETIME(6), issued_by INT NOT NULL, returned_by INT,
 request_id CHAR(36) NOT NULL UNIQUE,
 active_copy_id BIGINT GENERATED ALWAYS AS (IF(returned_at IS NULL,copy_id,NULL)) STORED UNIQUE,
 FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(copy_id) REFERENCES book_copies(id),
 FOREIGN KEY(policy_id) REFERENCES loan_policies(id), FOREIGN KEY(issued_by) REFERENCES users(id), FOREIGN KEY(returned_by) REFERENCES users(id),
 KEY ix_history(user_id,borrowed_at,id), KEY ix_overdue(returned_at,due_date), KEY ix_loan_reader(user_id,returned_at),
 CHECK(returned_at IS NULL OR returned_at>=borrowed_at), CHECK((returned_at IS NULL)=(returned_by IS NULL))
) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
-- next
CREATE TABLE IF NOT EXISTS reservations(
 id BIGINT AUTO_INCREMENT PRIMARY KEY, book_id INT NOT NULL, user_id INT NOT NULL, copy_id BIGINT,
 status VARCHAR(16) NOT NULL DEFAULT 'WAITING', requested_at DATETIME(6) NOT NULL, held_at DATETIME(6), expires_at DATETIME(6), closed_at DATETIME(6),
 active_user_id INT GENERATED ALWAYS AS (IF(status IN ('WAITING','HELD'),user_id,NULL)) STORED,
 held_copy_id BIGINT GENERATED ALWAYS AS (IF(status='HELD',copy_id,NULL)) STORED UNIQUE,
 UNIQUE(book_id,active_user_id),KEY ix_fifo(book_id,status,requested_at,id), KEY ix_expiry(status,expires_at),
 FOREIGN KEY(book_id) REFERENCES books(id), FOREIGN KEY(copy_id) REFERENCES book_copies(id), FOREIGN KEY(user_id) REFERENCES users(id),
 CHECK(status IN ('WAITING','HELD','CANCELLED','EXPIRED','FULFILLED')),
 CHECK(status<>'HELD' OR (copy_id IS NOT NULL AND held_at IS NOT NULL AND expires_at IS NOT NULL AND expires_at>held_at))
) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
-- next
CREATE TABLE IF NOT EXISTS fines(
 id BIGINT AUTO_INCREMENT PRIMARY KEY, loan_id BIGINT NOT NULL UNIQUE, overdue_days INT NOT NULL CHECK(overdue_days>0),
 amount DECIMAL(10,2) NOT NULL CHECK(amount>0), assessed_at DATETIME(6) NOT NULL, paid_at DATETIME(6), paid_by INT, receipt_no VARCHAR(48) UNIQUE,
 FOREIGN KEY(loan_id) REFERENCES loans(id), FOREIGN KEY(paid_by) REFERENCES users(id),
 CHECK((paid_at IS NULL)=(paid_by IS NULL) AND (paid_at IS NULL)=(receipt_no IS NULL))
) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
-- next
CREATE TABLE IF NOT EXISTS reviews(
 id BIGINT AUTO_INCREMENT PRIMARY KEY,user_id INT NOT NULL,book_id INT NOT NULL,rating TINYINT NOT NULL CHECK(rating BETWEEN 1 AND 5),
 body VARCHAR(1000),created_at DATETIME(6) NOT NULL,updated_at DATETIME(6) NOT NULL,UNIQUE(user_id,book_id),
 FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(book_id) REFERENCES books(id)
) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
-- next
CREATE TABLE IF NOT EXISTS reading_records(
 id BIGINT AUTO_INCREMENT PRIMARY KEY,user_id INT NOT NULL,book_id INT NOT NULL,file_hash CHAR(64) NOT NULL,
 position INT NOT NULL DEFAULT 0 CHECK(position>=0),started_at DATETIME(6) NOT NULL,updated_at DATETIME(6) NOT NULL,
 KEY ix_reading(user_id,book_id,file_hash,updated_at), FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(book_id) REFERENCES books(id)
) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
-- next
CREATE TABLE IF NOT EXISTS notifications(
 id BIGINT AUTO_INCREMENT PRIMARY KEY,user_id INT NOT NULL,kind VARCHAR(24) NOT NULL,body VARCHAR(500) NOT NULL,
 dedupe_key VARCHAR(128) NOT NULL UNIQUE,created_at DATETIME(6) NOT NULL,read_at DATETIME(6),
 KEY ix_unread(user_id,read_at,created_at), FOREIGN KEY(user_id) REFERENCES users(id)
) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
-- next
CREATE TABLE IF NOT EXISTS operation_logs(
 id BIGINT AUTO_INCREMENT PRIMARY KEY,actor_id INT,actor_kind VARCHAR(16) NOT NULL,action VARCHAR(40) NOT NULL,
 entity_type VARCHAR(40) NOT NULL, entity_id VARCHAR(64) NOT NULL,before_data JSON, after_data JSON, request_id CHAR(36) NOT NULL,
 created_at DATETIME(6) NOT NULL,KEY ix_audit(request_id), KEY ix_actor(actor_id,created_at),FOREIGN KEY(actor_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
