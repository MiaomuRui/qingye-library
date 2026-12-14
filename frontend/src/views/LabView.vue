<!-- 固定查询、数据库对象、ER 图和本机实测数据。 -->
<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { Play, ExternalLink } from "lucide-vue-next";
import { send, useAction, localTime, type Row } from "../api/course";
import DataGrid from "../components/DataGrid.vue";
interface Query {
  id: number;
  title: string;
  sql: string;
  params: string[];
}
interface Lab {
  objects: { kind: string; name: string }[];
  links: Row[];
  queries: Query[];
  examples: Row;
  demo: boolean;
  metadata_at?: string;
}
interface Run {
  columns: string[];
  list: Row[];
  truncated: boolean;
  captured_at: string;
  params: Row;
}
const tab = ref("只读查询"),
  lab = ref<Lab>(),
  choice = ref(1),
  params = ref<Row>({}),
  result = ref<Run>(),
  experiment = ref(1),
  evidence = ref<{ captured_at: string; result: Record<string, unknown> }>();
const kinds: Record<string, string> = {
  "BASE TABLE": "业务表",
  VIEW: "视图",
  PROCEDURE: "存储过程",
  FUNCTION: "函数",
  TRIGGER: "触发器",
  EVENT: "事件",
};
const names = [
  "并发借出最后一册",
  "重复归还与收款",
  "借阅事务回滚",
  "预约公平与顺延",
  "索引执行计划",
];
const labels: Record<string, string> = {
  user_id: "读者编号",
  book_id: "书目号",
  barcode: "馆藏码",
  author_id: "作者号",
  isbn: "ISBN",
  request_id: "请求号",
  reservation_id: "预约号",
};
const query = computed(() => lab.value?.queries[choice.value - 1]);
const { busy, perform, error } = useAction();
/** 读取授权的数据库对象与查询清单。 */
function load() {
  return perform(async () => {
    lab.value = await send<Lab>("/lab/objects");
    reset();
  });
}
/** 选择新模板时清空上一次查询，按所需字段构造参数。 */
function reset() {
  result.value = undefined;
  error.value = "";
  params.value = {};
  for (const key of query.value?.params ?? [])
    params.value[key] = lab.value!.examples[key];
  if (lab.value?.demo && choice.value === 17) params.value.user_id = 5;
  if (lab.value?.demo && choice.value === 28) params.value.book_id = 1;
}
/** 只发送已批准的查询编号和输入参数。 */
function run() {
  return perform(async () => {
    result.value = undefined;
    result.value = await send<Run>(
      `/lab/queries/${choice.value}/run`,
      "POST",
      params.value,
    );
  });
}
/** 加载实验编号对应的真实输出。 */
function readEvidence() {
  return perform(async () => {
    evidence.value = undefined;
    evidence.value = await send(`/lab/experiments/${experiment.value}`);
  });
}
/** 切换到 title 标签，按需拉取实验数据。 */
function change(title: string) {
  tab.value = title;
  error.value = "";
  if (title === "专项实验") void readEvidence();
}
onMounted(load);
</script>
<template>
  <main class="course lab">
    <header class="page-heading">
      <h1>数据库实验中心</h1>
      <span v-if="lab" class="demo-label"
        >MySQL · {{ lab.objects.length }} 个对象</span
      >
    </header>
    <div class="segmented" v-if="lab">
      <button
        v-for="t in ['只读查询', '对象清单', '实体关系', '专项实验']"
        :key="t"
        :class="{ active: tab === t }"
        @click="change(t)"
        :disabled="busy"
      >
        {{ t }}
      </button>
    </div>
    <p v-if="error" class="alert" role="alert">
      {{ error }} <button v-if="!lab" @click="load">重试</button>
    </p>
    <p v-if="tab === '对象清单' && lab?.metadata_at" class="sub">
      触发器和事件名称采集于 {{ localTime(lab.metadata_at) }}
    </p>
    <template v-if="lab">
      <template v-if="tab === '只读查询' && query">
        <form @submit.prevent="run">
          <select
            aria-label="选择查询"
            v-model.number="choice"
            @change="reset"
            :disabled="busy"
          >
            <option v-for="item in lab.queries" :key="item.id" :value="item.id">
              {{ String(item.id).padStart(2, "0") }} · {{ item.title }}
            </option>
          </select>
          <pre>{{ query.sql }}</pre>
          <div class="tools">
            <label v-for="key in query.params" :key="key"
              >{{ labels[key]
              }}<input
                :type="
                  key.endsWith('_id') && key !== 'request_id'
                    ? 'number'
                    : 'text'
                "
                v-model="params[key]"
                required
                :disabled="busy"
            /></label>
            <button class="button" :disabled="busy">
              <Play :size="16" />运行查询
            </button>
          </div>
        </form>
        <template v-if="result"
          ><p class="sub">
            {{ localTime(result.captured_at) }} ·
            {{ result.truncated ? "前 50 行" : `${result.list.length} 行` }}
          </p>
          <DataGrid
            raw
            :columns="Object.fromEntries(result.columns.map((k) => [k, k]))"
            :rows="result.list"
        /></template>
      </template>
      <div class="objects" v-else-if="tab === '对象清单'">
        <section v-for="(name, kind) in kinds" :key="kind">
          <h2>
            {{ name }} · {{ lab.objects.filter((o) => o.kind === kind).length }}
          </h2>
          <code
            v-for="obj in lab.objects.filter((o) => o.kind === kind)"
            :key="obj.name"
            >{{ obj.name }}</code
          >
        </section>
      </div>
      <template v-else-if="tab === '实体关系'"
        ><a
          class="inline line"
          href="/course-entities.png"
          target="_blank"
          rel="noopener"
          >打开原图 <ExternalLink :size="16" /></a
        ><img
          class="er"
          src="/course-entities.png"
          alt="青叶书房十六张表的实体关系图" />
        <h2>外键 · {{ lab.links.length }} 条</h2>
        <DataGrid
          :columns="{ child: '子表', field_name: '字段', parent: '父表' }"
          :rows="lab.links"
      /></template>
      <template v-else-if="tab === '专项实验'"
        ><select
          aria-label="选择实验"
          v-model.number="experiment"
          @change="readEvidence"
          :disabled="busy"
        >
          <option v-for="(name, i) in names" :value="i + 1" :key="name">
            {{ i + 1 }} · {{ name }}
          </option>
        </select>
        <template v-if="evidence"
          ><p class="sub">采集时间 {{ localTime(evidence.captured_at) }}</p>
          <dl>
            <div v-for="(value, key) in evidence.result" :key="key">
              <dt>{{ key }}</dt>
              <dd>
                <template
                  v-if="
                    value && typeof value === 'object' && !Array.isArray(value)
                  "
                >
                  <pre
                    v-for="(v, k) in value as Record<string, unknown>"
                    :key="k"
                    >{{ k }}　{{ v }}</pre></template
                ><template v-else>{{ value }}</template>
              </dd>
            </div>
          </dl></template
        >
      </template>
    </template>
  </main>
</template>
<style scoped>
.lab .tools {
  align-items: flex-end;
}
.lab label {
  display: grid;
  gap: 6px;
  min-width: 130px;
  max-width: 100%;
}
.lab select {
  width: 100%;
  text-overflow: ellipsis;
}
.objects {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(260px, 100%), 1fr));
  gap: 24px;
}
.objects section {
  border-top: 2px solid #b4d6cc;
  padding-top: 13px;
}
code {
  display: block;
  color: #365754;
  line-height: 2.05;
  overflow-wrap: anywhere;
  font-size: 13px;
}
.lab .sub {
  margin: 14px 0;
}
.er {
  display: block;
  max-width: 100%;
  margin: 18px auto;
}
dl > div {
  border-bottom: 1px solid var(--stroke);
  display: grid;
  grid-template-columns: minmax(100px, 24%) 1fr;
  padding: 14px 0;
  gap: 12px;
}
dt {
  font-weight: 600;
}
dd {
  margin: 0;
  min-width: 0;
  overflow-wrap: anywhere;
}
.lab pre {
  max-width: 100%;
}
</style>
