<!-- 电子借阅证和馆藏码共用的 CODE128 标签。 -->
<script setup lang="ts">
import { ref, watchEffect } from "vue";
import JsBarcode from "jsbarcode";
const props = defineProps<{ value: string }>(),
  element = ref<SVGSVGElement>();
watchEffect(() => {
  if (element.value && props.value)
    JsBarcode(element.value, props.value, {
      format: "CODE128",
      height: 50,
      width: 2,
      fontSize: 16,
      margin: 8,
      lineColor: "#132e2b",
    });
});
</script>
<template>
  <svg ref="element" class="code-label" role="img" :aria-label="value"></svg>
</template>
<style scoped>
.code-label {
  display: block;
  max-width: 100%;
  height: auto;
  border-radius: 5px;
}
</style>
