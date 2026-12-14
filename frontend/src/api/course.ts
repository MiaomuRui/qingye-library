/** 课程业务的请求、状态中文名与本地时间展示。 */
import { ref } from "vue";
import {
  ApiError,
  request,
  downloadResource,
  isRequestCancelled,
  errorMessage,
} from "./client";
import { useLibraryStore } from "../stores/library";

export type Row = Record<string, string | number | boolean | null>;
export interface Result<T = Row> {
  list: T[];
  total: number;
  page: number;
  page_size: number;
}
export const states: Record<string, string> = {
  ACTIVE: "正常",
  FROZEN: "已冻结",
  CLOSED: "已注销",
  DISABLED: "已停用",
  AVAILABLE: "在馆",
  LOANED: "借出",
  HELD: "留书待取",
  REPAIR: "维修中",
  LOST: "遗失",
  RETIRED: "报废",
  WAITING: "排队中",
  CANCELLED: "已取消",
  EXPIRED: "已过期",
  FULFILLED: "已取书",
  OVERDUE: "已逾期",
  RETURNED: "已归还",
  UNPAID: "待缴",
  PAID: "已缴",
  CURRENT: "当前版本",
  OLD: "历史版本",
  FUTURE: "待生效",
  UNREAD: "未读",
  READ: "已读",
  reader: "读者",
  librarian: "图书管理员",
  admin: "系统管理员",
  COPY_STATUS_CHANGED: "馆藏状态变更",
  USER_CHANGED: "用户变更",
  BOOK_CHANGED: "书目变更",
  FINE_PAID: "登记缴费",
  POLICY_PUBLISHED: "规则发布",
  DUE: "到期提醒",
  OVERDUE_NOTICE: "逾期提醒",
  FINE: "罚款通知",
  HOLD: "到馆提醒",
};

/** 将服务器 UTC 时刻 value 转为上海时间。 */
export function localTime(value: unknown) {
  return value
    ? new Date(String(value)).toLocaleString("zh-CN", {
        timeZone: "Asia/Shanghai",
        hour12: false,
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "未记录";
}

/** 根据列名 key 格式化 value，保留数值零和原始编号。 */
export function display(key: string, value: unknown) {
  if (value === null || value === undefined || value === "") return "—";
  if (key.endsWith("_at")) return localTime(value);
  if (
    [
      "amount",
      "estimated",
      "fine_cap",
      "fine_per_day",
      "received",
      "assessed",
    ].includes(key)
  )
    return `¥${Number(value).toFixed(2)}`;
  if (["status", "role", "action", "kind"].includes(key))
    return states[String(value)] ?? String(value);
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

/** 按 path、method 和 body 发送业务请求，沿用原应用令牌。 */
export function send<T = Row>(path: string, method = "GET", body?: unknown) {
  return request<T>(path, {
    method,
    body: body instanceof FormData ? body : JSON.stringify(body),
  });
}

/** 管理一个独立操作的等待、权限过期和错误展示。 */
export function useAction() {
  const store = useLibraryStore(),
    busy = ref(false),
    error = ref("");
  /** 在当前会话运行 task，返回是否成功。 */
  async function perform(task: () => Promise<void>) {
    if (busy.value) return false;
    busy.value = true;
    error.value = "";
    try {
      await task();
      return true;
    } catch (reason) {
      if (isRequestCancelled(reason)) return false;
      if (reason instanceof ApiError && reason.status === 401)
        store.expireSession();
      else error.value = errorMessage(reason);
      return false;
    } finally {
      busy.value = false;
    }
  }
  return { perform, error, busy };
}

/** 下载指定 kind 的借阅报表。 */
export async function exportCsv(kind: "loans" | "overdue") {
  const blob = await downloadResource(`/reports/export?kind=${kind}`);
  const url = URL.createObjectURL(blob),
    a = document.createElement("a");
  a.href = url;
  a.download = kind === "loans" ? "借阅流水.csv" : "逾期未还.csv";
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
