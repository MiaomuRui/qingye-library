<!-- 支持状态、时间、操作列及服务端分页的业务记录表。 -->
<script setup lang="ts">
import { ChevronLeft, ChevronRight } from "lucide-vue-next";
import { display, type Row } from "../api/course";
defineProps<{
  columns: Record<string, string>;
  rows: Row[];
  total?: number;
  page?: number;
  size?: number;
  busy?: boolean;
  raw?: boolean;
}>();
defineEmits<{ page: [page: number] }>();
</script>
<template>
  <div class="scroll-table" :aria-busy="busy">
    <table>
      <thead>
        <tr>
          <th v-for="(label, key) in columns" :key="key">{{ label }}</th>
          <th v-if="$slots.default">操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(row, index) in rows" :key="String(row.id ?? index)">
          <td
            v-for="(_, key) in columns"
            :key="key"
            :class="{
              wrap: [
                'name',
                'body',
                'note',
                'location',
                'entity_type',
                'after_data',
              ].includes(key),
            }"
          >
            <template v-if="raw">{{ row[key] ?? 'NULL' }}</template>
            <span v-else-if="key === 'status'" :class="['badge', row.status]">{{
              display(key, row[key])
            }}</span>
            <RouterLink
              v-else-if="key === 'name' && row.book_id"
              class="inline"
              :to="`/books/${row.book_id}`"
              >{{ row.name }}</RouterLink
            >
            <template v-else>{{ display(key, row[key]) }}</template>
          </td>
          <td v-if="$slots.default"><slot :row="row" /></td>
        </tr>
      </tbody>
    </table>
    <div v-if="!rows.length" class="empty" role="status">
      {{ busy ? "正在查询…" : "暂无符合条件的记录" }}
    </div>
  </div>
  <div class="pager" v-if="total !== undefined && page && size">
    <span>共 {{ total }} 条记录</span>
    <div class="line">
      <button
        aria-label="上一页"
        :disabled="busy || page <= 1"
        @click="$emit('page', page - 1)"
      >
        <ChevronLeft :size="16" />
      </button>
      <span>{{ page }} / {{ Math.max(1, Math.ceil(total / size)) }}</span>
      <button
        aria-label="下一页"
        :disabled="busy || page * size >= total"
        @click="$emit('page', page + 1)"
      >
        <ChevronRight :size="16" />
      </button>
    </div>
  </div>
</template>
