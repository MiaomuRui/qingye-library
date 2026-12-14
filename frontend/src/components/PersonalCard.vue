<!-- 个人中心的借阅证、姓名及密码入口。 -->
<script setup lang="ts">
import { ref } from "vue";
import { KeyRound, Pencil, Check } from "lucide-vue-next";
import { send, useAction, states } from "../api/course";
import { useLibraryStore } from "../stores/library";
import BarcodeLabel from "./BarcodeLabel.vue";
const store = useLibraryStore(),
  editing = ref(false),
  name = ref(store.session!.name);
const { perform, error, busy } = useAction();
/** 保存本人的显示姓名并立即更新当前会话。 */
function save() {
  return perform(async () => {
    const result = await send("/auth/me", "PATCH", { name: name.value });
    store.session!.name = String(result.name);
    editing.value = false;
  });
}
</script>
<template>
  <section class="identity" v-if="store.session">
    <div>
      <p>青叶书房 · 电子借阅证</p>
      <h2>
        {{ store.session.name }}
        <button
          class="text-button"
          title="编辑姓名"
          @click="editing = !editing"
        >
          <Pencil :size="16" />
        </button>
      </h2>
      <form v-if="editing" class="line" @submit.prevent="save">
        <input
          v-model.trim="name"
          maxlength="60"
          required
          aria-label="姓名"
        /><button class="icon-button" :disabled="busy" aria-label="保存姓名">
          <Check :size="18" />
        </button>
      </form>
      <p v-if="error" class="alert">{{ error }}</p>
      <p>{{ store.session.username }} · {{ states[store.session.role] }}</p>
    </div>
    <BarcodeLabel :value="store.session.cardNo" />
    <RouterLink class="button secondary" to="/change-password"
      ><KeyRound :size="16" />修改密码</RouterLink
    >
  </section>
</template>
<style scoped>
.identity {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  background: #eef7f4;
  padding: 22px;
  margin-bottom: 22px;
  border-radius: 8px;
}
.identity h2 {
  font-size: 23px;
  margin: 4px 0;
}
.identity p {
  color: #486967;
}
.identity input {
  max-width: 180px;
}
.identity > div {
  min-width: 0;
  overflow-wrap: anywhere;
}
</style>
