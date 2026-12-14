/** 业务记录的固定列、筛选条件和入口。 */
export type RecordSpec = {
  title: string;
  columns: Record<string, string>;
  states?: string[];
  search?: string;
  date?: boolean;
  create?: string;
};
const holds = {
  name: "书名",
  status: "状态",
  ahead: "前方人数",
  barcode: "留书码",
  expires_at: "取书截止",
  requested_at: "申请时间",
};
const holdStates = ["WAITING", "HELD", "FULFILLED", "CANCELLED", "EXPIRED"];
const charges = {
  name: "书名",
  barcode: "馆藏码",
  overdue_days: "逾期天数",
  amount: "应收",
  status: "状态",
  assessed_at: "结算时间",
  receipt_no: "收据号",
  paid_at: "缴费时间",
};
const borrower = { reader: "读者", card_no: "借阅证号" };
const search = "书名、姓名、证号或馆藏码";
export const rules: Record<string, string> = {
  max_loans: "最多在借（册）",
  loan_days: "借期（天）",
  max_renewals: "续借次数",
  renew_days: "续借（天）",
  hold_hours: "留书（小时）",
  fine_per_day: "日费率（元）",
  fine_cap: "上限（元）",
};
export const specs: Record<string, RecordSpec> = {
  "/me/loans": {
    title: "我的借阅",
    columns: {
      name: "书名",
      barcode: "馆藏码",
      status: "状态",
      due_date: "应还日",
      renew_count: "续借次数",
      estimated: "预估罚款",
      borrowed_at: "借出时间",
      returned_at: "归还时间",
    },
    states: ["LOANED", "OVERDUE", "RETURNED"],
    search: "书名或馆藏码",
    date: true,
  },
  "/me/reservations": {
    title: "我的预约",
    columns: holds,
    states: holdStates,
    search: "书名或馆藏码",
    date: true,
  },
  "/me/fines": {
    title: "我的账单",
    columns: charges,
    states: ["UNPAID", "PAID"],
    search: "书名或收据号",
  },
  "/me/reading": {
    title: "阅读历史",
    columns: {
      name: "书名",
      position: "阅读位置（字）",
      status: "版本",
      updated_at: "最后阅读",
    },
    search: "书名",
  },
  "/me/notifications": {
    title: "消息中心",
    columns: {
      kind: "类型",
      body: "消息内容",
      created_at: "收到时间",
      status: "状态",
    },
    states: ["UNREAD", "READ"],
    search: "消息内容",
  },
  "/copies": {
    title: "馆藏管理",
    columns: {
      barcode: "馆藏码",
      name: "书名",
      location: "馆藏位置",
      status: "状态",
      reader: "借阅人",
      acquired_at: "入库时间",
    },
    states: ["AVAILABLE", "LOANED", "HELD", "REPAIR", "LOST", "RETIRED"],
    search: "书名、条码、位置或 ISBN",
    create: "副本入库",
  },
  "/categories": {
    title: "图书分类",
    columns: { id: "分类号", name: "名称", titles: "书目数", status: "状态" },
    search: "分类名称",
    create: "新增分类",
  },
  "/authors": {
    title: "作者资料",
    columns: { id: "作者号", name: "姓名", note: "备注", titles: "书目数" },
    search: "姓名、编号或备注",
    create: "新增作者",
  },
  "/manage/reservations": {
    title: "预约管理",
    columns: { ...borrower, ...holds },
    states: holdStates,
    search,
    date: true,
  },
  "/manage/fines": {
    title: "缴费登记",
    columns: { ...borrower, ...charges },
    states: ["UNPAID", "PAID"],
    search,
    date: true,
  },
  "/manage/loans": {
    title: "逾期未还",
    columns: {
      ...borrower,
      name: "书名",
      barcode: "馆藏码",
      due_date: "应还日",
      estimated: "预估罚款",
      borrowed_at: "借出时间",
    },
    search,
    date: true,
  },
  "/admin/users": {
    title: "用户管理",
    columns: {
      id: "编号",
      username: "账号",
      name: "姓名",
      role: "角色",
      card_no: "借阅证号",
      status: "状态",
      created_at: "注册时间",
    },
    search: "姓名、账号或证号",
    states: ["ACTIVE", "FROZEN", "CLOSED"],
  },
  "/admin/policies": {
    title: "借阅规则",
    columns: { id: "版本", status: "状态", effective_at: "生效时间", ...rules },
    create: "发布新规则",
  },
  "/admin/logs": {
    title: "操作日志",
    columns: {
      created_at: "操作时间",
      actor: "操作人",
      action: "动作",
      entity_type: "对象",
      entity_id: "对象号",
      request_id: "请求编号",
    },
    search: "人员、对象或请求编号",
    date: true,
    states: [
      "BOOK_CHANGED",
      "USER_CHANGED",
      "COPY_STATUS_CHANGED",
      "FINE_PAID",
      "POLICY_PUBLISHED",
    ],
  },
};
export const groups: Record<string, string[]> = {
  "/me/profile": ["/me/fines", "/me/reading"],
  "/manage/catalog": ["/categories", "/authors"],
  "/manage/copies": ["/copies"],
  "/manage/fines": ["/manage/fines", "/manage/loans"],
};
