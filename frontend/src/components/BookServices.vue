<!-- 图书详情中的馆藏、预约、评分和读者评价。 -->
<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElRate } from "element-plus";
import "element-plus/es/components/rate/style/css";
import { CalendarPlus, BookOpen } from "lucide-vue-next";
import {
  send,
  useAction,
  states,
  type Row,
  type Result,
  localTime,
} from "../api/course";
import { type Book, useLibraryStore } from "../stores/library";
const props = defineProps<{ book: Book }>();
const emit = defineEmits<{ changed: [] }>();
const store = useLibraryStore(),
  { perform, error, busy } = useAction();
const locations = ref<Row[]>([]),
  rating = ref(0),
  body = ref("");
const reviews = ref<
  Result & {
    average: string | null;
    my_rating: number | null;
    my_body: string | null;
  }
>();
/** 获取 page 页书评及当前读者自己的评分。 */
async function load(page = 1) {
  const data = await send<NonNullable<typeof reviews.value>>(
    `/books/${props.book.id}/reviews?page_size=5&page=${page}`,
  );
  reviews.value = data;
  rating.value = data.my_rating ?? 0;
  body.value = data.my_body ?? "";
}
/** 提交当前书目的预约并刷新库存。 */
function reserve() {
  return perform(async () => {
    const result = await send("/reservations", "POST", {
      book_id: Number(props.book.id),
    });
    store.notify(`预约成功，前方还有 ${result.ahead} 人`);
    emit("changed");
  });
}
/** 保存或修改本人的评分与文字。 */
function submit() {
  return perform(async () => {
    await send(`/books/${props.book.id}/reviews`, "PUT", {
      rating: rating.value,
      body: body.value,
    });
    store.notify("评价已保存");
    await load();
  });
}
onMounted(() =>
  perform(async () => {
    locations.value = await send<Row[]>(`/books/${props.book.id}/copies`);
    await load();
  }),
);
</script>
<template>
  <section class="course services">
    <div class="bar">
      <h2>馆藏与借阅</h2>
      <div class="line">
        <RouterLink class="button" v-if="book.file" :to="`/read/${book.id}`"
          ><BookOpen :size="16" />在线阅读</RouterLink
        >
        <RouterLink
          v-if="book.reservation"
          to="/me/reservations"
          class="button secondary"
          >{{ states[book.reservation] }} · 查看预约</RouterLink
        >
        <button
          v-else-if="book.circulating && !book.available"
          class="button"
          :disabled="busy"
          @click="reserve"
        >
          <CalendarPlus :size="16" />预约排队
        </button>
      </div>
    </div>
    <p class="sub">
      {{
        book.total
          ? `馆藏 ${book.total} 册 · 当前可借 ${book.available} 册`
          : "暂无实体馆藏"
      }}
      <span v-if="book.isbn"> · ISBN {{ book.isbn }}</span>
    </p>
    <p class="sub" v-if="book.publisher">
      {{ book.publisher }} · {{ book.edition }} {{ book.publication_date }}
    </p>
    <div class="shelves">
      <div v-for="copy in locations" :key="String(copy.barcode)">
        <span>{{ copy.barcode }} · {{ copy.location }}</span
        ><span :class="['badge', copy.status]">{{
          states[String(copy.status)]
        }}</span>
      </div>
    </div>
    <p v-if="error" class="alert" role="alert">{{ error }}</p>
    <section v-if="reviews" class="reviews">
      <h2>
        读者评价
        <span class="sub">{{
          reviews.average
            ? `平均 ${reviews.average} 分 · ${reviews.total} 人评分`
            : "暂无评分"
        }}</span>
      </h2>
      <form @submit.prevent="submit">
        <ElRate
          v-model="rating"
          aria-label="我的评分"
          :colors="['#d69c32', '#d69c32', '#d69c32']"
        />
        <textarea
          v-model.trim="body"
          rows="3"
          maxlength="1000"
          placeholder="写下你的阅读感受（选填）"
          aria-label="评价正文"
        />
        <button class="button secondary" :disabled="busy || !rating">
          {{ reviews.my_rating ? "更新评价" : "发表评价" }}
        </button>
      </form>
      <article v-for="review in reviews.list" :key="String(review.id)">
        <div class="bar">
          <strong>{{ review.name }} · {{ review.rating }} 分</strong
          ><small>{{ localTime(review.updated_at) }}</small>
        </div>
        <p>{{ review.body }}</p>
      </article>
      <div class="pager" v-if="reviews.total > 5">
        <button
          :disabled="reviews.page === 1 || busy"
          @click="perform(() => load(reviews!.page - 1))"
        >
          上页</button
        >{{ reviews.page }} / {{ Math.ceil(reviews.total / 5)
        }}<button
          :disabled="reviews.page * 5 >= reviews.total || busy"
          @click="perform(() => load(reviews!.page + 1))"
        >
          下页
        </button>
      </div>
    </section>
  </section>
</template>
<style scoped>
.services {
  margin-top: 24px;
  border-top: 1px solid #dfebe8;
  padding-top: 18px;
}
.services h2 {
  margin: 0;
}
.shelves {
  display: grid;
  gap: 6px;
  margin-top: 12px;
}
.shelves > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 7px;
  padding: 8px 0;
  border-bottom: 1px solid #ecf0ef;
  font-size: 13px;
  flex-wrap: wrap;
}
.reviews {
  margin-top: 24px;
}
.reviews article {
  border-top: 1px solid #e2eeeb;
  padding: 13px 0;
  overflow-wrap: anywhere;
}
.reviews form {
  margin: 10px 0 20px;
}
.reviews textarea {
  margin: 5px 0;
}
.reviews .pager button {
  width: 56px;
}
</style>
