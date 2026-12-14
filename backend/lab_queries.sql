/* 青叶智慧图书馆管理系统，MySQL 8.0 只读查询模板。
   所有时间戳使用 UTC，应还日期及统计月份按上海当地日期计算。
   接口绑定命名参数，示例读者、作者、书目和预约号依次为 4、7、4、498。
   身份由后端核验。直接在 MySQL 客户端运行时请使用课程材料中的查询示例。
   个人明细及审计查询限获准人员。查询 10 和 20 在数据正常时应返回零行。
*/

-- 01  按规范化的 ISBN 查询指定版本。
SELECT id, name, edition, publisher, isbn
FROM books WHERE isbn = :isbn AND archived_at IS NULL;

-- 02  扫描一册纸书，查馆藏位置与状态。
SELECT c.id AS copy_id, c.barcode, b.name, c.location, c.status
FROM book_copies AS c JOIN books AS b ON b.id = c.book_id
WHERE c.barcode = :barcode;

-- 03  用作者号而非姓名查作品，允许同名作者。
SELECT b.id, b.name, b.edition, ba.author_order
FROM book_authors AS ba JOIN books AS b ON b.id = ba.book_id
WHERE ba.author_id = :author_id AND b.published = 1 AND b.archived_at IS NULL
ORDER BY b.name, b.id;

-- 04  查找合著书，并按署名次序输出作者。
SELECT b.id, b.name, COUNT(*) AS author_count,
       GROUP_CONCAT(a.name ORDER BY ba.author_order SEPARATOR '、') AS byline
FROM books AS b JOIN book_authors AS ba ON ba.book_id = b.id
JOIN authors AS a ON a.id = ba.author_id
WHERE b.archived_at IS NULL GROUP BY b.id, b.name HAVING COUNT(*) >= 2;

-- 05  查找附有 TXT、尚未登记实体副本的上架书目。
SELECT b.id, b.name FROM books AS b
WHERE b.file_format = 'TXT' AND b.file_path IS NOT NULL
  AND b.published = 1 AND b.archived_at IS NULL
  AND NOT EXISTS (SELECT 1 FROM book_copies AS c WHERE c.book_id = b.id);

-- 06  包含零副本书目。总册数包括维修、遗失的副本，排除报废。
SELECT b.id, b.name,
       COUNT(CASE WHEN c.status <> 'RETIRED' THEN c.id END) AS total_copies,
       COUNT(CASE WHEN c.status = 'AVAILABLE' THEN c.id END) AS available_copies
FROM books AS b LEFT JOIN book_copies AS c ON c.book_id = b.id
WHERE b.archived_at IS NULL GROUP BY b.id, b.name ORDER BY b.id;

-- 07  按分类分别统计书目数和实体册数，避免把多册书重复当成多个版本。
SELECT g.id, COALESCE(g.name, '未分类') AS category_name,
       COUNT(DISTINCT b.id) AS titles, COUNT(c.id) AS copies
FROM books AS b LEFT JOIN categories AS g ON g.id = b.category_id
LEFT JOIN book_copies AS c ON c.book_id = b.id AND c.status <> 'RETIRED'
WHERE b.archived_at IS NULL GROUP BY g.id, g.name ORDER BY copies DESC;

-- 08  有流通馆藏但当前没有可借副本的书目。预约资格还须单独校验。
SELECT b.id, b.name FROM books AS b JOIN book_copies AS c ON c.book_id = b.id
WHERE b.published = 1 AND b.archived_at IS NULL
  AND c.status IN ('AVAILABLE','LOANED','HELD')
GROUP BY b.id, b.name HAVING SUM(c.status = 'AVAILABLE') = 0;

-- 09  按位置列出正在维修的实体书。
SELECT c.location, c.barcode, b.name FROM book_copies AS c
JOIN books AS b ON b.id = c.book_id WHERE c.status = 'REPAIR'
ORDER BY c.location, c.barcode;

-- 10  核查副本状态和未还借阅是否一一对应，含重复在借。
SELECT c.id, c.barcode, c.status, COUNT(l.id) AS open_count
FROM book_copies AS c LEFT JOIN loans AS l ON l.copy_id = c.id AND l.returned_at IS NULL
GROUP BY c.id, c.barcode, c.status
HAVING COUNT(l.id) <> CASE WHEN c.status = 'LOANED' THEN 1 ELSE 0 END;

-- 11  读者借阅历史，借出时刻相同时用流水号稳定排序。
SELECT l.id, l.copy_id, l.borrowed_at, l.due_date, l.returned_at
FROM loans AS l WHERE l.user_id = :user_id
ORDER BY l.borrowed_at DESC, l.id DESC LIMIT 20;

-- 12  当前在借，优先显示最先到期的书。
SELECT l.id, b.name, c.barcode, l.due_date, l.renew_count
FROM loans AS l JOIN book_copies AS c ON c.id = l.copy_id
JOIN books AS b ON b.id = c.book_id
WHERE l.user_id = :user_id AND l.returned_at IS NULL ORDER BY l.due_date, l.id;

-- 13  三天后到期的未还记录。
SELECT l.id, l.user_id, l.due_date FROM loans AS l
WHERE l.returned_at IS NULL
  AND l.due_date = DATE(UTC_TIMESTAMP() + INTERVAL 8 HOUR) + INTERVAL 3 DAY;

-- 14  按借出时的政策预估逾期金额，尚未归还时不写账单。
WITH d AS (SELECT DATE(UTC_TIMESTAMP() + INTERVAL 8 HOUR) AS today)
SELECT l.id, l.user_id, l.due_date, DATEDIFF(d.today, l.due_date) AS late_days,
       LEAST(p.fine_cap, DATEDIFF(d.today, l.due_date) * p.fine_per_day) AS estimated
FROM loans AS l JOIN loan_policies AS p ON p.id = l.policy_id CROSS JOIN d
WHERE l.returned_at IS NULL AND l.due_date < d.today ORDER BY late_days DESC, l.id;

-- 15  读者平均值包含从未借过书的普通读者。
WITH totals AS (
  SELECT u.id, COUNT(l.id) AS n FROM users AS u LEFT JOIN loans AS l ON l.user_id = u.id
  WHERE u.role = 'reader' GROUP BY u.id
)
SELECT id, n FROM totals WHERE n > (SELECT AVG(n) FROM totals) ORDER BY n DESC, id;

-- 16  书目排队，申请时刻相同则按主键排序。
SELECT id, requested_at, ROW_NUMBER() OVER (ORDER BY requested_at, id) AS queue_no
FROM reservations WHERE book_id = :book_id AND status = 'WAITING'
ORDER BY requested_at, id;

-- 17  先给所有排队者编号，再仅返回本人的前方等待人数。
WITH q AS (
  SELECT id, user_id, ROW_NUMBER() OVER (ORDER BY requested_at, id) AS queue_no
  FROM reservations WHERE book_id = :book_id AND status = 'WAITING'
)
SELECT id, queue_no - 1 AS ahead FROM q WHERE id = :reservation_id AND user_id = :user_id;

-- 18  本人仍在有效期内的留书。
SELECT r.id, b.name, c.barcode, r.expires_at FROM reservations AS r
JOIN books AS b ON b.id = r.book_id
JOIN book_copies AS c ON c.id = r.copy_id AND c.book_id = r.book_id
WHERE r.user_id = :user_id AND r.status = 'HELD' AND r.expires_at > UTC_TIMESTAMP(6)
ORDER BY r.expires_at;

-- 19  超时尚未处理的留书，等于截止时刻即算过期。
SELECT id, book_id, copy_id, expires_at FROM reservations
WHERE status = 'HELD' AND expires_at <= UTC_TIMESTAMP(6) ORDER BY expires_at, id;

-- 20  同一人同一书是否存在重复的有效预约。
SELECT user_id, book_id, COUNT(*) AS active_rows FROM reservations
WHERE status IN ('WAITING','HELD') GROUP BY user_id, book_id HAVING COUNT(*) > 1;

-- 21  含今日的最近 30 个上海自然日。使用左闭右开区间筛选 UTC 字段。
WITH d AS (SELECT DATE(UTC_TIMESTAMP() + INTERVAL 8 HOUR) AS today)
SELECT b.id, b.name, COUNT(*) AS issue_count FROM loans AS l
JOIN book_copies AS c ON c.id = l.copy_id JOIN books AS b ON b.id = c.book_id CROSS JOIN d
WHERE l.borrowed_at >= d.today - INTERVAL 29 DAY - INTERVAL 8 HOUR
  AND l.borrowed_at < d.today + INTERVAL 1 DAY - INTERVAL 8 HOUR
GROUP BY b.id, b.name ORDER BY issue_count DESC, b.id LIMIT 10;

-- 22  按月统计注册日期已知、当前角色仍为读者的账号。未知日期单独核对。
SELECT DATE_FORMAT(created_at + INTERVAL 8 HOUR, '%Y-%m') AS month_key, COUNT(*) AS new_readers
FROM users WHERE role = 'reader' AND created_at IS NOT NULL
GROUP BY month_key ORDER BY month_key;

-- 23  含今日的最近 30 个上海自然日，读者活跃度按借出笔数排名。
WITH d AS (SELECT DATE(UTC_TIMESTAMP() + INTERVAL 8 HOUR) AS today)
SELECT l.user_id, COUNT(*) AS issue_count FROM loans AS l
JOIN users AS u ON u.id = l.user_id CROSS JOIN d
WHERE u.role = 'reader' AND l.borrowed_at >= d.today - INTERVAL 29 DAY - INTERVAL 8 HOUR
  AND l.borrowed_at < d.today + INTERVAL 1 DAY - INTERVAL 8 HOUR
GROUP BY l.user_id ORDER BY issue_count DESC, l.user_id LIMIT 10;

-- 24  未归档书目按分类占比，保留未分类项目。
WITH g AS (
  SELECT category_id, COUNT(*) AS n FROM books WHERE archived_at IS NULL GROUP BY category_id
)
SELECT COALESCE(c.name, '未分类') AS category_name, g.n,
       ROUND(100.0 * g.n / NULLIF(SUM(g.n) OVER (), 0), 2) AS percentage
FROM g LEFT JOIN categories AS c ON c.id = g.category_id ORDER BY g.n DESC, g.category_id;

-- 25  没有可流通副本时返回 NULL，前端显示“暂无可流通馆藏”。
SELECT COUNT(*) AS circulating, COUNT(CASE WHEN c.status = 'LOANED' THEN 1 END) AS on_loan,
       ROUND(100.0 * SUM(c.status = 'LOANED') / NULLIF(COUNT(*),0), 2) AS percentage
FROM book_copies AS c JOIN books AS b ON b.id = c.book_id
WHERE b.archived_at IS NULL AND c.status IN ('AVAILABLE','LOANED','HELD');

-- 26  实收按缴纳日汇总，排除待收账单。
SELECT DATE_FORMAT(paid_at + INTERVAL 8 HOUR, '%Y-%m') AS month_key,
       COUNT(*) AS receipts, SUM(amount) AS actual_income
FROM fines WHERE paid_at IS NOT NULL GROUP BY month_key ORDER BY month_key;

-- 27  显示评分均值与样本数，无人评分的书均值为 NULL。
SELECT b.id, b.name, COUNT(r.id) AS votes, ROUND(AVG(r.rating),2) AS avg_rating
FROM books AS b LEFT JOIN reviews AS r ON r.book_id = b.id
WHERE b.published = 1 AND b.archived_at IS NULL GROUP BY b.id, b.name ORDER BY b.id;

-- 28  只恢复同一读者、同一版本的最新阅读位置。
SELECT r.id, r.book_id, r.position, r.updated_at FROM reading_records AS r
JOIN books AS b ON b.id = r.book_id AND b.file_hash = r.file_hash
WHERE r.user_id = :user_id AND r.book_id = :book_id AND b.published = 1 AND b.archived_at IS NULL
ORDER BY r.updated_at DESC, r.id DESC LIMIT 1;

-- 29  本人未读消息数。
SELECT COUNT(*) AS unread_count FROM notifications WHERE user_id = :user_id AND read_at IS NULL;

-- 30  用一次请求关联变更轨迹。示例 UUID 需换为演示操作的请求号。
SELECT id, actor_kind, actor_id, action, entity_type, entity_id, created_at
FROM operation_logs WHERE request_id = :request_id
ORDER BY created_at, id;
