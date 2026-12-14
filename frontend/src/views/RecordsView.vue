<!-- 读者个人记录、馆藏、目录、收费与系统管理共用的分页视图。 -->
<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElDialog } from "element-plus";
import "element-plus/es/components/dialog/style/css";
import { Plus, Download, Search, RotateCcw, Printer } from "lucide-vue-next";
import DataGrid from "../components/DataGrid.vue";
import PersonalCard from "../components/PersonalCard.vue";
import BarcodeLabel from "../components/BarcodeLabel.vue";
import { groups, rules, specs } from "./records";
import { useLibraryStore } from "../stores/library";
import {
  send,
  useAction,
  states,
  exportCsv,
  type Row,
  type Result,
  display,
} from "../api/course";

const route = useRoute(),
  router = useRouter(),
  store = useLibraryStore();
const tabs = groups[route.path] ?? [route.path],
  tab = ref(tabs[0]),
  spec = computed(() => specs[tab.value]);
const result = ref<Result>(),
  filters = ref({
    q: String(route.query.q ?? ""),
    status: "",
    start: "",
    end: "",
  });
const { busy, error, perform } = useAction(),
  mutation = useAction();
const item = ref<Row>(),
  draft = ref<Row>({}),
  dialog = ref(false),
  action = ref("");
const matching = ref<Row[]>([]),
  lookup = ref(""),
  lookupAction = useAction();
const count = 12;
const readOnly = computed(() =>
  ["馆藏标签", "日志详情"].includes(action.value),
);
const hasActions = computed(
  () =>
    ![
      "/me/fines",
      "/manage/reservations",
      "/manage/loans",
      "/admin/policies",
    ].includes(tab.value),
);
/** 将当前筛选及活动页 n 发送给后端，删除最后一行后回到上一页。 */
async function load(n = 1) {
  await perform(async () => {
    const params = new URLSearchParams({
      page_size: String(count),
      page: String(n),
    });
    for (const [key, value] of Object.entries(filters.value))
      if (value) params.set(key, value);
    if (tab.value === "/manage/loans") params.set("status", "OVERDUE");
    let next = await send<Result>(`${tab.value}?${params}`);
    if (next.total && next.list.length === 0 && n > 1) {
      params.set("page", String(Math.ceil(next.total / count)));
      next = await send<Result>(`${tab.value}?${params}`);
    }
    result.value = next;
  });
}
/** 切换记录类型 path 并重置筛选。 */
function switchTab(path: string) {
  if (busy.value) return;
  filters.value = { q: "", status: "", start: "", end: "" };
  tab.value = path;
  result.value = undefined;
  void load();
}
/** 打开名为 label 的业务弹窗，row 为空时新增记录。 */
function open(label: string, row?: Row) {
  action.value = label;
  item.value = row;
  mutation.error.value = "";
  lookupAction.error.value = "";
  lookup.value = "";
  matching.value = [];
  const current = result.value?.list.find((r) => r.status === "CURRENT");
  draft.value = {
    name: "",
    note: "",
    enabled: true,
    status: "AVAILABLE",
    barcode: "",
    location: "",
    book_id: "",
    receipt_no: "",
    ...row,
  };
  if (tab.value === "/categories")
    draft.value.enabled = Boolean(draft.value.enabled);
  if (tab.value === "/admin/policies") {
    draft.value = { effective_at: "" };
    for (const key of Object.keys(rules))
      draft.value[key] = current?.[key] ?? result.value?.list[0]?.[key] ?? 0;
  }
  dialog.value = true;
}
/** 使用书名或 ISBN 选择入库书目。 */
function findBooks() {
  return lookupAction.perform(async () => {
    matching.value = (
      await send<Result>(
        "/books?scope=all&page_size=30&q=" + encodeURIComponent(lookup.value),
      )
    ).list;
    draft.value.book_id = matching.value[0]?.id ?? "";
  });
}
/** 只提交指定 keys 对应的可写字段。 */
function fields(...keys: string[]) {
  return Object.fromEntries(keys.map((k) => [k, draft.value[k]]));
}
/** 根据弹窗操作提交变更，后端成功后再刷新页面。 */
async function submit() {
  const path = tab.value,
    row = item.value,
    id = row?.id;
  const success = await mutation.perform(async () => {
    switch (path) {
      case "/me/loans":
        await send(`/loans/${id}/renew`, "POST");
        break;
      case "/me/reservations":
        await send(`/reservations/${id}`, "DELETE");
        break;
      case "/me/notifications":
        await send(`/notifications/${id}`, "PATCH");
        break;
      case "/manage/fines":
        await send(`/fines/${id}/pay`, "POST", fields("receipt_no", "amount"));
        break;
      case "/copies":
        if (row)
          await send(`/copies/${id}`, "PATCH", fields("status", "location"));
        else
          await send(
            "/copies",
            "POST",
            fields("barcode", "location", "book_id"),
          );
        break;
      case "/categories":
      case "/authors":
        await send(
          path + (row ? `/${id}` : ""),
          row ? "PATCH" : "POST",
          fields("name", path === "/authors" ? "note" : "enabled"),
        );
        break;
      case "/admin/users":
        await send(`/admin/users/${id}`, "PATCH", fields("role", "status"));
        break;
      case "/admin/policies":
        await send(path, "POST", {
          ...fields(...Object.keys(rules)),
          effective_at: new Date(
            String(draft.value.effective_at) + "+08:00",
          ).toISOString(),
        });
        break;
      default:
        throw new Error("此操作不可用");
    }
  });
  if (!success) return;
  dialog.value = false;
  store.notify(`${action.value}已完成`);
  if (
    path === "/admin/users" &&
    String(id) === store.session?.id &&
    (row?.role !== draft.value.role || row?.status !== draft.value.status)
  ) {
    store.expireSession();
    await router.replace("/login");
    return;
  }
  await load(row ? result.value?.page : 1);
}
/** 打印当前馆藏标签。 */
function printLabel() {
  window.print();
}
onMounted(() => load());
</script>
<template>
  <main class="course records">
    <header class="page-heading">
      <h1>{{ route.meta.title }}</h1>
      <div class="line">
        <button
          class="button secondary"
          v-if="tab === '/manage/loans'"
          @click="perform(() => exportCsv('overdue'))"
        >
          <Download :size="16" />导出逾期清单
        </button>
        <button
          class="button"
          v-if="spec.create"
          :disabled="busy"
          @click="open(spec.create)"
        >
          <Plus :size="17" />{{ spec.create }}
        </button>
      </div>
    </header>
    <PersonalCard v-if="route.path === '/me/profile'" />
    <div class="segmented" v-if="tabs.length > 1">
      <button
        v-for="path in tabs"
        :key="path"
        :class="{ active: path === tab }"
        :disabled="busy"
        @click="switchTab(path)"
      >
        {{ specs[path].title }}
      </button>
    </div>
    <form
      v-if="spec.search || spec.states || spec.date"
      class="tools"
      @submit.prevent="load()"
    >
      <input
        v-if="spec.search"
        v-model.trim="filters.q"
        type="search"
        :aria-label="spec.search"
        :placeholder="spec.search"
        maxlength="128"
      />
      <select v-if="spec.states" v-model="filters.status" aria-label="状态">
        <option value="">
          {{ tab === "/admin/logs" ? "全部动作" : "全部状态" }}
        </option>
        <option v-for="value in spec.states" :key="value" :value="value">
          {{ states[value] }}
        </option>
      </select>
      <template v-if="spec.date"
        ><input type="date" v-model="filters.start" aria-label="起始日" /><input
          type="date"
          v-model="filters.end"
          aria-label="截止日"
      /></template>
      <button class="button" :disabled="busy"><Search :size="16" />查询</button
      ><button
        type="button"
        class="icon-button"
        aria-label="清空筛选"
        title="清空筛选"
        :disabled="busy"
        @click="switchTab(tab)"
      >
        <RotateCcw :size="16" />
      </button>
    </form>
    <p v-if="error" class="alert" role="alert">{{ error }}</p>
    <DataGrid
      :rows="result?.list ?? []"
      :columns="spec.columns"
      :total="result?.total"
      :page="result?.page"
      :size="count"
      :busy="busy"
      @page="load"
    >
      <template v-if="hasActions" #default="{ row }">
        <template v-if="tab === '/me/loans'"
          ><button
            v-if="!row.renew_block"
            class="text-button"
            @click="open('续借', row)"
          >
            续借</button
          ><span v-else class="muted">{{ row.renew_block }}</span></template
        >
        <template v-else-if="tab === '/me/reservations'"
          ><button
            v-if="['WAITING', 'HELD'].includes(String(row.status))"
            class="text-button"
            @click="open('取消预约', row)"
          >
            取消预约</button
          ><span v-else>已结束</span></template
        >
        <template v-else-if="tab === '/me/notifications'"
          ><button
            v-if="!row.read_at"
            class="text-button"
            @click="open('标记已读', row)"
          >
            标记已读</button
          ><span v-else>{{ display("read_at", row.read_at) }}</span></template
        >
        <RouterLink
          v-else-if="tab === '/me/reading'"
          class="inline"
          :to="`/read/${row.book_id}`"
          >继续阅读</RouterLink
        >
        <template v-else-if="tab === '/manage/fines'"
          ><button
            v-if="!row.paid_at"
            class="text-button"
            @click="open('登记缴费', row)"
          >
            登记缴费</button
          ><span v-else>已结清</span></template
        >
        <template v-else-if="tab === '/copies'"
          ><button class="text-button" @click="open('馆藏标签', row)">
            标签</button
          ><button
            v-if="!['HELD', 'LOANED', 'RETIRED'].includes(String(row.status))"
            class="text-button"
            @click="open('变更馆藏', row)"
          >
            变更
          </button></template
        >
        <button
          v-else-if="tab === '/admin/logs'"
          class="text-button"
          @click="open('日志详情', row)"
        >
          详情
        </button>
        <button
          v-else-if="row.status !== 'CLOSED'"
          class="text-button"
          @click="open(tab === '/admin/users' ? '修改权限' : '编辑资料', row)"
        >
          {{ tab === "/admin/users" ? "权限与状态" : "编辑" }}
        </button>
      </template>
    </DataGrid>
    <ElDialog
      v-model="dialog"
      :title="action"
      width="530px"
      :close-on-click-modal="false"
      :show-close="!mutation.busy.value"
      :close-on-press-escape="!mutation.busy.value"
      destroy-on-close
    >
      <form @submit.prevent="submit">
        <p v-if="item?.name" class="soft">
          {{ item.name }} {{ item.barcode || item.card_no || "" }}
        </p>
        <template v-if="action === '馆藏标签'"
          ><div class="print-code">
            <strong>{{ item?.name }}</strong
            ><BarcodeLabel :value="String(item?.barcode)" />
            <p>{{ item?.location }}</p>
          </div>
          <button type="button" class="button" @click="printLabel">
            <Printer :size="16" />打印
          </button></template
        >
        <template v-else-if="action === '日志详情'"
          ><p>{{ display("action", item?.action) }} · {{ item?.actor }}</p>
          <pre>
变更前　{{ item?.before_data || "无" }}
变更后　{{ item?.after_data || "无" }}</pre>
          <p>请求号 {{ item?.request_id }}</p></template
        >
        <template v-else-if="tab === '/copies'">
          <template v-if="!item"
            ><div class="tools">
              <input
                type="search"
                v-model="lookup"
                placeholder="输入书名或 ISBN"
                aria-label="入库书目"
                @keydown.enter.prevent="findBooks"
              /><button
                type="button"
                class="button secondary"
                @click="findBooks"
              >
                查找书目
              </button>
            </div>
            <p class="alert" v-if="lookupAction.error.value">
              {{ lookupAction.error.value }}
            </p>
            <label class="field"
              >书目<select v-model="draft.book_id" required>
                <option value="" disabled>请选择书目</option>
                <option
                  v-for="book in matching"
                  :key="String(book.id)"
                  :value="book.id"
                >
                  {{ book.name }} · {{ book.author }} · #{{ book.id }}
                </option>
              </select></label
            >
            <label class="field"
              >馆藏码<input
                required
                v-model.trim="draft.barcode"
                maxlength="32"
                pattern="[A-Za-z0-9_\-]+"
            /></label>
          </template>
          <label v-else class="field"
            >馆藏状态<select v-model="draft.status">
              <option
                v-for="s in ['AVAILABLE', 'REPAIR', 'LOST', 'RETIRED']"
                :key="s"
                :value="s"
              >
                {{ states[s] }}
              </option>
            </select></label
          >
          <p v-if="draft.status === 'RETIRED'" class="alert">
            报废后该册将永久退出流通。
          </p>
          <label class="field"
            >位置<input v-model.trim="draft.location" maxlength="80" required
          /></label>
        </template>
        <template v-else-if="tab === '/authors' || tab === '/categories'">
          <label class="field"
            >{{ tab === "/authors" ? "作者姓名" : "分类名称"
            }}<input
              v-model.trim="draft.name"
              required
              :maxlength="tab === '/authors' ? 60 : 40"
          /></label>
          <label class="field" v-if="tab === '/authors'"
            >备注<input v-model.trim="draft.note" maxlength="255"
          /></label>
          <label class="line" v-else
            ><input type="checkbox" v-model="draft.enabled" />启用分类</label
          >
        </template>
        <template v-else-if="tab === '/admin/users'"
          ><label class="field"
            >角色<select v-model="draft.role">
              <option
                v-for="s in ['reader', 'librarian', 'admin']"
                :key="s"
                :value="s"
              >
                {{ states[s] }}
              </option>
            </select></label
          >
          <label class="field"
            >账号状态<select v-model="draft.status">
              <option
                v-for="s in ['ACTIVE', 'FROZEN', 'CLOSED']"
                :key="s"
                :value="s"
              >
                {{ states[s] }}
              </option>
            </select></label
          >
          <p class="alert" v-if="draft.status === 'CLOSED'">
            注销后不可重新启用，历史记录继续保留。
          </p>
        </template>
        <div v-else-if="tab === '/admin/policies'" class="edit-grid">
          <label class="field wide"
            >生效时间（北京时间）<input
              v-model="draft.effective_at"
              type="datetime-local"
              required
          /></label>
          <label v-for="(label, k) in rules" :key="k" class="field"
            >{{ label
            }}<input
              v-model.number="draft[k]"
              type="number"
              min="0"
              :step="k.startsWith('fine') ? '0.01' : '1'"
              required
          /></label>
        </div>
        <template v-else-if="tab === '/manage/fines'"
          ><p class="soft">
            {{ item?.reader }} · 应收 {{ display("amount", item?.amount) }}
          </p>
          <label class="field"
            >线下收据号<input
              required
              v-model.trim="draft.receipt_no"
              maxlength="48"
              placeholder="输入唯一收据号" /></label
        ></template>
        <p v-else-if="tab === '/me/loans'">
          当前应还日为 {{ item?.due_date }}，确认使用一次续借机会？
        </p>
        <p v-else-if="tab === '/me/reservations'">
          取消后将释放排位和已保留的副本，确认取消？
        </p>
        <p v-else-if="tab === '/me/notifications'">{{ item?.body }}</p>
        <p v-if="mutation.error.value" role="alert" class="alert">
          {{ mutation.error.value }}
        </p>
        <div class="action-line" v-if="!readOnly">
          <button
            type="button"
            :disabled="mutation.busy.value"
            @click="dialog = false"
          >
            返回</button
          ><button class="button" :disabled="mutation.busy.value">
            {{ mutation.busy.value ? "提交中…" : "确认" + action }}
          </button>
        </div>
      </form>
    </ElDialog>
  </main>
</template>
<style>
.print-code {
  display: grid;
  justify-items: center;
  padding: 15px;
  gap: 4px;
}
@media print {
  body:has(.print-code) * {
    visibility: hidden;
  }
  body .print-code,
  body .print-code * {
    visibility: visible;
  }
  body .print-code {
    position: fixed;
    top: 0;
    left: 0;
  }
  body:has(.print-code) .el-overlay {
    background: none;
  }
}
</style>
