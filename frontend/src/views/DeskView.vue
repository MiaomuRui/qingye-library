<!-- 馆员借还查验、确认、回执与历史流水。 -->
<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import {
  ScanBarcode,
  Check,
  Download,
  RefreshCw,
  Contact,
  BookOpen,
} from "lucide-vue-next";
import {
  send,
  states,
  useAction,
  localTime,
  exportCsv,
  type Row,
  type Result,
} from "../api/course";
import DataGrid from "../components/DataGrid.vue";
import { useLibraryStore } from "../stores/library";
const store = useLibraryStore();

const mode = ref<"借出" | "归还">("借出"),
  card = ref(""),
  barcode = ref("");
const member = ref<Row>(),
  copy = ref<Row>(),
  receipt = ref<Row>(),
  history = ref<Result>(),
  page = ref(1),
  q = ref(""),
  status = ref(""),
  start = ref(""),
  end = ref("");
const { busy, error, perform } = useAction(),
  list = useAction();
const columns = {
  name: "书名",
  barcode: "馆藏码",
  reader: "读者",
  card_no: "证号",
  borrowed_at: "借出时间",
  due_date: "应还日",
  status: "状态",
  returned_at: "归还时间",
};
let requestId = crypto.randomUUID();
watch(
  [mode, card, barcode],
  () => {
    member.value = undefined;
    copy.value = undefined;
    error.value = "";
    requestId = crypto.randomUUID();
  },
  { flush: "sync" },
);
watch(mode, () => {
  receipt.value = undefined;
  card.value = "";
  barcode.value = "";
});
/** 按 n 页和当前筛选条件读取流水。 */
function load(n = 1) {
  return list.perform(async () => {
    const params = new URLSearchParams({
      q: q.value,
      page: String(n),
      page_size: "10",
      status: status.value,
    });
    if (start.value) params.set("start", start.value);
    if (end.value) params.set("end", end.value);
    history.value = await send<Result>("/manage/loans?" + params);
    page.value = n;
  });
}
/** 查验输入并在第二次提交时按原借阅号或请求号办理。 */
function submit() {
  return perform(async () => {
    receipt.value = undefined;
    if (!copy.value) {
      const [item, reader] = await Promise.all([
        send(`/copies/by-barcode/${encodeURIComponent(barcode.value)}`),
        mode.value === "借出"
          ? send(`/desk/readers/${encodeURIComponent(card.value)}`)
          : undefined,
      ]);
      copy.value = item;
      member.value = reader;
      if (mode.value === "归还" && !item.loan_id)
        error.value = "该副本没有未归还的借阅。";
      return;
    }
    const result =
      mode.value === "借出"
        ? await send("/loans", "POST", {
            card_no: card.value,
            barcode: barcode.value,
            request_id: requestId,
          })
        : await send(`/loans/${copy.value.loan_id}/return`, "POST", {
            barcode: barcode.value,
          });
    card.value = "";
    barcode.value = "";
    receipt.value = result;
    await load();
  });
}
onMounted(() => load());
</script>
<template>
  <main class="course desk">
    <header class="page-heading">
      <h1>借还工作台</h1>
      <RouterLink to="/manage/reservations" class="inline">预约队列</RouterLink>
    </header>
    <section class="grid-two desk-top">
      <form class="panel" @submit.prevent="submit">
        <div class="segmented">
          <button
            type="button"
            :class="{ active: mode === '借出' }"
            :disabled="busy"
            @click="mode = '借出'"
          >
            办理借出</button
          ><button
            type="button"
            :class="{ active: mode === '归还' }"
            :disabled="busy"
            @click="mode = '归还'"
          >
            办理归还
          </button>
        </div>
        <label class="field" v-if="mode === '借出'"
          ><span class="line"><Contact :size="16" />借阅证号</span
          ><input
            v-model.trim="card"
            :disabled="busy"
            maxlength="32"
            autocomplete="off"
            required
            placeholder="扫描或输入借阅证号"
        /></label>
        <label class="field"
          ><span class="line"><ScanBarcode :size="16" />馆藏条码</span
          ><input
            v-model.trim="barcode"
            :disabled="busy"
            maxlength="32"
            autocomplete="off"
            required
            placeholder="扫描或输入馆藏码"
        /></label>
        <p v-if="error" class="alert" role="alert">{{ error }}</p>
        <button
          class="button"
          :disabled="busy || Boolean(copy && mode === '归还' && !copy.loan_id)"
        >
          <Check v-if="copy" :size="17" /><ScanBarcode v-else :size="17" />{{
            busy ? "办理中…" : copy ? "确认" + mode : "查验信息"
          }}
        </button>
      </form>
      <section class="confirmation">
        <template v-if="receipt"
          ><h2 class="line"><Check :size="21" />{{ mode }}成功</h2>
          <strong>{{ receipt.name }}</strong>
          <p>{{ receipt.barcode }} · 借阅号 {{ receipt.id }}</p>
          <p v-if="mode === '借出'">
            {{ receipt.reader }} · 应还日 {{ receipt.due_date }}
          </p>
          <template v-else
            ><p>归还去向 · {{ states[String(receipt.status)] }}</p>
            <p v-if="receipt.expires_at">
              保留至 {{ localTime(receipt.expires_at) }}
            </p>
            <RouterLink
              v-if="receipt.fine_id"
              :to="`/manage/fines?q=${receipt.barcode}`"
              class="inline"
              >待缴 ¥{{ Number(receipt.amount).toFixed(2) }} ·
              登记缴费</RouterLink
            >
            <p v-else>本次无逾期费用</p></template
          >
        </template>
        <template v-else-if="copy"
          ><h2>核对{{ mode }}信息</h2>
          <strong>{{ copy.name }}</strong>
          <p>
            {{ copy.barcode }} · {{ states[String(copy.status)] }} ·
            {{ copy.location }}
          </p>
          <template v-if="member"
            ><p>
              {{ member.name }} · {{ member.card_no }} ·
              {{ states[String(member.status)] }}
            </p>
            <p>
              在借 {{ member.active_count }} / {{ member.max_loans }} 册 · 逾期
              {{ member.overdue_count }} 册
            </p>
            <p>预计应还 {{ member.due_date }}</p></template
          >
          <template v-else-if="copy.loan_id"
            ><p>{{ copy.reader }} · {{ copy.card_no }}</p>
            <p>
              借阅号 {{ copy.loan_id }} · 应还日 {{ copy.due_date }}
            </p></template
          >
        </template>
        <template v-else
          ><BookOpen :size="34" :stroke-width="1.4" />
          <h2>等待查验</h2>
          <p>经办人 · {{ store.session?.name }}</p></template
        >
      </section>
    </section>
    <div class="bar">
      <h2>借阅流水</h2>
      <button
        class="text-button"
        :disabled="list.busy.value"
        @click="list.perform(() => exportCsv('loans'))"
      >
        <Download :size="16" />导出全部流水
      </button>
    </div>
    <form class="tools" @submit.prevent="load()">
      <input
        type="search"
        aria-label="查找流水"
        v-model.trim="q"
        placeholder="书名、馆藏码、姓名或证号"
      /><select v-model="status" aria-label="借阅状态">
        <option value="">全部状态</option>
        <option
          v-for="s in ['LOANED', 'OVERDUE', 'RETURNED']"
          :key="s"
          :value="s"
        >
          {{ states[s] }}
        </option>
      </select>
      <input type="date" aria-label="借出起始日期" v-model="start" /><input
        type="date"
        aria-label="借出结束日期"
        v-model="end"
      /><button class="button" :disabled="list.busy.value">查询</button
      ><button
        type="button"
        class="icon-button"
        title="刷新"
        @click="load(page)"
      >
        <RefreshCw :size="16" />
      </button>
    </form>
    <p class="alert" v-if="list.error.value">{{ list.error.value }}</p>
    <DataGrid
      :columns="columns"
      :rows="history?.list ?? []"
      :total="history?.total"
      :page="page"
      :size="10"
      :busy="list.busy.value"
      @page="load"
    />
  </main>
</template>
<style scoped>
.desk-top {
  margin-bottom: 26px;
}
.confirmation {
  padding: 24px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: flex-start;
  gap: 12px;
  color: #396963;
  background: #eff7f4;
  border-radius: 8px;
  overflow-wrap: anywhere;
}
.confirmation h2 {
  margin: 0;
}
.confirmation strong {
  font-size: 22px;
  color: #154e48;
}
.desk .bar h2 {
  margin: 0;
}
.desk .bar {
  margin-bottom: 12px;
}
</style>
