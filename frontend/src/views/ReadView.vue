<!-- 按 Unicode 码点分段阅读，换页时提交带时间戳的版本进度。 -->
<script setup lang="ts">
import { ref, computed, onMounted, watch } from "vue";
import { useRoute } from "vue-router";
import {
  ArrowLeft,
  Moon,
  Sun,
  Minus,
  Plus,
  ChevronLeft,
  ChevronRight,
  Bookmark,
} from "lucide-vue-next";
import { useAction, send } from "../api/course";
interface Session {
  id: number;
  name: string;
  position: number;
  updated_at: string;
  content: string;
  changed: boolean;
}
const route = useRoute(),
  { perform, busy, error } = useAction(),
  book = ref<Session>();
const font = ref(Number(localStorage.getItem("qingye.font") ?? 18)),
  night = ref(localStorage.getItem("qingye.night") === "1"),
  line = ref(Number(localStorage.getItem("qingye.leading") ?? 2));
watch([font, line, night], () => {
  localStorage.setItem("qingye.font", String(font.value));
  localStorage.setItem("qingye.leading", String(line.value));
  localStorage.setItem("qingye.night", night.value ? "1" : "0");
});
const width = 650,
  position = ref(0),
  root = ref<HTMLElement>(),
  chars = computed(() => Array.from(book.value?.content ?? ""));
const total = computed(() =>
    Math.max(1, Math.ceil(chars.value.length / width)),
  ),
  index = computed(() =>
    Math.min(total.value, Math.floor(position.value / width) + 1),
  );
const text = computed(() =>
  chars.value.slice((index.value - 1) * width, index.value * width).join(""),
);
/** 新建本次阅读并恢复原有进度。 */
function open() {
  return perform(async () => {
    const data = await send<Session>(
      `/books/${route.params.id}/reading`,
      "POST",
    );
    book.value = data;
    position.value = data.position;
  });
}
/** 将已读位置更新到 offset，按 scroll 决定是否回到页首。 */
function go(offset: number, scroll = true) {
  return perform(async () => {
    const current = book.value!;
    const next = await send<{ updated_at: string; position: number }>(
      `/reading/${current.id}`,
      "PATCH",
      {
        position: Math.min(chars.value.length, Math.max(0, offset)),
        updated_at: current.updated_at,
      },
    );
    current.updated_at = next.updated_at;
    position.value = next.position;
    if (scroll) root.value?.scrollIntoView({ block: "start" });
  });
}
onMounted(open);
</script>
<template>
  <main class="course reading" :class="{ night }" ref="root">
    <header class="bar">
      <RouterLink class="line" :to="`/books/${route.params.id}`"
        ><ArrowLeft :size="16" />图书详情</RouterLink
      >
      <div class="line">
        <button
          class="icon-button"
          title="减小字号"
          :disabled="font <= 14"
          @click="font--"
        >
          <Minus :size="17" /></button
        >{{ font }}
        <button
          class="icon-button"
          title="增大字号"
          :disabled="font >= 30"
          @click="font++"
        >
          <Plus :size="17" />
        </button>
        <select v-model.number="line" aria-label="行距">
          <option :value="1.6">紧凑</option>
          <option :value="2">标准</option>
          <option :value="2.5">宽松</option>
        </select>
        <button
          class="icon-button"
          title="切换夜间模式"
          @click="night = !night"
        >
          <Sun v-if="night" :size="18" /><Moon v-else :size="18" />
        </button>
      </div>
    </header>
    <p v-if="error" class="alert">
      {{ error }} <button @click="open">重新打开</button>
    </p>
    <template v-if="book">
      <p v-if="book.changed" class="soft">电子书已换版，本次从开头阅读。</p>
      <h1>{{ book.name }}</h1>
      <article :style="{ fontSize: font + 'px', lineHeight: line }">
        <span class="read-part">{{
          Array.from(text)
            .slice(0, position - (index - 1) * width)
            .join("")
        }}</span
        ><Bookmark
          v-if="position > (index - 1) * width"
          :size="15"
          class="marker"
        />{{
          Array.from(text)
            .slice(position - (index - 1) * width)
            .join("")
        }}
      </article>
      <div class="bar">
        <button
          class="line"
          :disabled="busy || index <= 1"
          @click="go((index - 2) * width)"
        >
          <ChevronLeft :size="16" />上一页</button
        ><span
          >{{ index }} / {{ total }} 页 · 已读
          {{ Math.round((position / chars.length) * 100) }}%</span
        >
        <button
          class="line"
          :disabled="busy || position === chars.length"
          @click="go(index * width, index !== total)"
        >
          {{
            index === total
              ? position === chars.length
                ? "已读完"
                : "标记读完"
              : "下一页"
          }}<ChevronRight :size="16" />
        </button>
      </div>
      <input
        type="range"
        aria-label="阅读位置"
        :max="chars.length"
        min="0"
        :value="position"
        :disabled="busy"
        @change="go(Number(($event.target as HTMLInputElement).value), false)"
      />
    </template>
    <p v-else-if="busy">正在打开电子书…</p>
  </main>
</template>
<style scoped>
.reading {
  padding: 20px 5%;
  margin: auto;
  max-width: 920px;
  background: #fbfcf9;
}
.reading header {
  border-bottom: 1px solid #839b9730;
  padding-bottom: 14px;
}
.reading h1 {
  margin: 24px 0;
  text-align: center;
}
.reading article {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-family: SimSun, serif;
  margin-bottom: 30px;
}
.reading select {
  width: auto;
}
.marker {
  color: #b36d23;
}
.reading input {
  accent-color: #2e7a6d;
  padding: 0;
  background: transparent;
}
.night {
  background: #1d292b;
  color: #dae3df;
}
.night h1,
.night button,
.night select {
  background: inherit;
  color: inherit;
}
.reading .line {
  gap: 5px;
}
@media (max-width: 600px) {
  .reading {
    padding: 12px;
  }
  .reading .bar {
    justify-content: center;
  }
  .reading > .bar {
    gap: 8px;
  }
}
</style>
