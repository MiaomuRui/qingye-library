<!-- 馆藏、借阅趋势、分类和账务统计，数据来自 MySQL 报表。 -->
<script setup lang="ts">
import { nextTick, onMounted, onBeforeUnmount, ref } from "vue";
import { init, use, type ECharts } from "echarts/core";
import { LineChart, PieChart } from "echarts/charts";
import { TooltipComponent, GridComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { ArrowLeftRight, ArrowUpRight, RefreshCw } from "lucide-vue-next";
import { send, useAction, type Row } from "../api/course";
import DataGrid from "../components/DataGrid.vue";
use([LineChart, PieChart, TooltipComponent, GridComponent, CanvasRenderer]);
interface Report {
  titles: number;
  copies: number;
  available: number;
  loaned: number;
  held: number;
  utilization: string | null;
  overdue: number;
  waiting: number;
  readers: number;
  unknown_date: number;
  today_issues: number;
  today_returns: number;
  outstanding: string;
  trend: { d: string; issues: number }[];
  active: Row[];
  popular: Row[];
  categories: { name: string; n: number }[];
  months: Row[];
}
const data = ref<Report>(),
  trend = ref<HTMLElement>(),
  categories = ref<HTMLElement>(),
  { perform, busy, error } = useAction();
const ranking = ref<"popular" | "active">("popular");
let line: ECharts | undefined, pie: ECharts | undefined;
const observer = new ResizeObserver(() => {
  line?.resize();
  pie?.resize();
});
/** 载入指标，按真实图表容器的宽度渲染。 */
function load() {
  return perform(async () => {
    const report = await send<Report>("/reports/dashboard");
    data.value = report;
    await nextTick();
    if (!trend.value || !categories.value) return;
    if (!line) {
      line = init(trend.value);
      observer.observe(trend.value);
    }
    if (!pie) {
      pie = init(categories.value);
      observer.observe(categories.value);
    }
    line.setOption({
      animation: false,
      grid: { top: 15, bottom: 31, left: 35, right: 16 },
      tooltip: { trigger: "axis", renderMode: "richText" },
      xAxis: {
        type: "category",
        boundaryGap: false,
        data: report.trend.map((x) => x.d.slice(5)),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: "#647575", hideOverlap: true },
      },
      yAxis: {
        type: "value",
        minInterval: 1,
        splitLine: { lineStyle: { color: "#e4eeeb", type: "dashed" } },
      },
      series: [
        {
          name: "借出笔数",
          type: "line",
          data: report.trend.map((x) => Number(x.issues)),
          symbolSize: 6,
          smooth: 0.25,
          itemStyle: { color: "#217e72" },
          areaStyle: { color: "#cdebe2", opacity: 0.5 },
        },
      ],
    });
    pie.setOption({
      animation: false,
      color: [
        "#287971",
        "#e3a34a",
        "#617cb0",
        "#cc7867",
        "#7aa77e",
        "#9f8bba",
        "#55a9b9",
        "#ba9751",
        "#53978c",
        "#dc9c94",
        "#a4b7d1",
        "#b4c98c",
        "#d3aa67",
        "#b585ac",
        "#65897c",
        "#99c2ce",
        "#e6c8a9",
        "#9cadbb",
        "#d3dfda",
      ],
      tooltip: {
        trigger: "item",
        renderMode: "richText",
        formatter: "{b} · {c} 种 ({d}%)",
      },
      series: [
        {
          type: "pie",
          radius: ["47%", "76%"],
          label: { show: false },
          itemStyle: { borderColor: "#fff", borderWidth: 2 },
          data: report.categories.map((x) => ({
            name: x.name,
            value: Number(x.n),
          })),
        },
      ],
    });
  });
}
onMounted(load);
onBeforeUnmount(() => {
  observer.disconnect();
  line?.dispose();
  pie?.dispose();
});
</script>
<template>
  <main class="course dashboard">
    <header class="page-heading">
      <div>
        <h1>馆务概览</h1>
        <p class="sub" v-if="data">
          今日借出 {{ data.today_issues }} 笔 · 归还 {{ data.today_returns }} 笔
          · 排队 {{ data.waiting }} 人次
        </p>
      </div>
      <div class="line">
        <button
          title="刷新统计"
          class="icon-button"
          :disabled="busy"
          @click="load"
        >
          <RefreshCw :size="18" /></button
        ><RouterLink to="/manage/desk" class="button"
          ><ArrowLeftRight :size="17" />办理借还</RouterLink
        >
      </div>
    </header>
    <p v-if="error" class="alert">{{ error }}</p>
    <template v-if="data">
      <section class="metrics">
        <div>
          <span>馆藏总册数</span
          ><strong>{{ Number(data.copies).toLocaleString() }}</strong
          ><small>{{ data.titles }} 种书目</small>
        </div>
        <div>
          <span>在馆可借</span
          ><strong>{{ Number(data.available).toLocaleString() }}</strong
          ><small>另有 {{ data.held }} 册留书</small>
        </div>
        <div>
          <span>当前借出</span><strong>{{ data.loaned }}</strong
          ><small>{{
            data.utilization === null
              ? "暂无可流通馆藏"
              : `利用率 ${data.utilization}%`
          }}</small>
        </div>
        <div>
          <RouterLink to="/manage/fines"
            ><span>逾期未还 <ArrowUpRight :size="13" /></span
            ><strong class="risk">{{ data.overdue }}</strong
            ><small>已结算待缴 ¥{{ data.outstanding }}</small></RouterLink
          >
        </div>
      </section>
      <section class="charts">
        <div>
          <div class="bar">
            <h2>借阅趋势</h2>
            <span class="muted">近 30 天 · 笔</span>
          </div>
          <div
            class="chart"
            ref="trend"
            role="img"
            aria-label="每日借出数量折线图"
          ></div>
        </div>
        <div>
          <div class="bar">
            <h2>馆藏分类</h2>
            <span class="muted">按书目数</span>
          </div>
          <div class="class-chart">
            <div
              class="chart"
              ref="categories"
              role="img"
              aria-label="馆藏分类占比环形图"
            ></div>
            <div class="class-number">
              <strong>{{ data.titles }}</strong
              ><span>种</span>
            </div>
          </div>
          <details>
            <summary>分类明细 · {{ data.categories.length }} 项</summary>
            <div class="bar" v-for="cat in data.categories" :key="cat.name">
              <span>{{ cat.name }}</span
              >{{ cat.n }} 种 · {{ ((100 * cat.n) / data.titles).toFixed(1) }}%
            </div>
          </details>
        </div>
      </section>
      <section class="lower">
        <div>
          <div class="bar">
            <div class="segmented">
              <button
                :class="{ active: ranking === 'popular' }"
                @click="ranking = 'popular'"
              >
                热门图书</button
              ><button
                :class="{ active: ranking === 'active' }"
                @click="ranking = 'active'"
              >
                活跃读者
              </button>
            </div>
            <small>近 30 天</small>
          </div>
          <div v-for="(r, i) in data[ranking]" class="rank" :key="String(r.id)">
            <b>{{ i + 1 }}</b
            ><RouterLink v-if="ranking === 'popular'" :to="`/books/${r.id}`">{{
              r.name
            }}</RouterLink
            ><span v-else>{{ r.name }}</span
            ><span>{{ r.n }} 笔</span>
          </div>
          <p v-if="!data[ranking].length" class="empty">暂无记录</p>
        </div>
        <div>
          <div class="bar">
            <h2>月度统计</h2>
            <small
              >读者 {{ data.readers }} 人 · 注册日期未知
              {{ data.unknown_date }} 人</small
            >
          </div>
          <DataGrid
            :columns="{
              month_key: '月份',
              issues: '借出',
              returns_count: '归还',
              readers: '新增读者',
              assessed: '应收',
              received: '实收',
            }"
            :rows="data.months"
          />
        </div>
      </section>
    </template>
    <p v-else-if="busy" class="empty">正在汇总馆藏数据…</p>
  </main>
</template>
<style scoped>
.charts,
.lower {
  display: grid;
  grid-template-columns: minmax(0, 1.9fr) minmax(0, 1fr);
  gap: 30px;
}
.charts > div,
.lower > div {
  min-width: 0;
}
.charts h2,
.lower h2 {
  margin: 0;
}
.charts .muted,
small,
.rank {
  font-size: 13px;
  color: #607674;
}
.chart {
  height: 230px;
  width: 100%;
  margin-top: 12px;
}
.charts {
  border-bottom: 1px solid var(--stroke);
  padding-bottom: 19px;
}
.class-chart {
  position: relative;
}
.class-number {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  pointer-events: none;
}
.class-number strong {
  font-size: 22px;
  color: var(--ink);
}
summary {
  cursor: pointer;
  font-size: 13px;
  color: #277069;
  text-align: center;
}
details .bar {
  padding: 5px;
  font-size: 13px;
}
.lower {
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.55fr);
  margin-top: 22px;
}
.lower > div > .bar {
  min-height: 44px;
  margin-bottom: 12px;
}
.lower .segmented {
  margin: 0;
  border: 0;
}
.rank {
  display: grid;
  grid-template-columns: 24px 1fr 44px;
  align-items: center;
  padding: 11px 0;
  gap: 8px;
  border-bottom: 1px solid #edf2f0;
}
.rank a {
  color: #2a4645;
}
.rank a:hover {
  color: #28736f;
  text-decoration: underline;
}
.rank b {
  color: #267269;
}
.lower :deep(.scroll-table) {
  max-height: 420px;
}
.lower :deep(th) {
  position: sticky;
  top: 0;
}
.lower :deep(td),
.lower :deep(th) {
  padding: 11px 9px;
}
@media (max-width: 1060px) {
  .lower {
    grid-template-columns: 1fr;
  }
  .charts {
    gap: 18px;
    grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr);
  }
}
@media (max-width: 680px) {
  .charts {
    grid-template-columns: 1fr;
  }
  .chart {
    height: 205px;
  }
  .lower .segmented {
    gap: 12px;
  }
}
</style>
