<script setup lang="ts">
/** 投顾五步教程页（PyPortfolioOpt cookbook 顺序：风险收益模型→均值方差→进阶约束→BL→HRP）。 */
import { computed, ref } from 'vue'
import { ADVISOR_FIVE_STEPS, fiveStepIndex } from '../composables/useAdvisorFiveSteps'
import MdButton from './MdButton.vue'
import MdCard from './MdCard.vue'

const idx = ref(0)
const current = computed(() => ADVISOR_FIVE_STEPS[idx.value])

function go(stepIndex: number): void {
  idx.value = Math.max(0, Math.min(ADVISOR_FIVE_STEPS.length - 1, stepIndex))
}

function next(): void {
  idx.value = fiveStepIndex(idx.value, 'next')
}

function prev(): void {
  idx.value = fiveStepIndex(idx.value, 'prev')
}
</script>

<template>
  <MdCard variant="outlined" class="five-steps" data-testid="advisor-five-steps">
    <div class="fs-head">
      <div>
        <strong>投顾组合优化五步教程</strong>
        <p class="muted">参照 PyPortfolioOpt cookbook 顺序：风险收益模型 → 均值方差 → 进阶约束 → Black-Litterman → HRP</p>
      </div>
      <div class="fs-nav">
        <MdButton variant="outlined" small :disabled="idx === 0" data-action="five-step-prev" @click="prev">上一步</MdButton>
        <span class="num">{{ idx + 1 }} / {{ ADVISOR_FIVE_STEPS.length }}</span>
        <MdButton variant="tonal" small :disabled="idx === ADVISOR_FIVE_STEPS.length - 1"
                  data-action="five-step-next" @click="next">下一步</MdButton>
      </div>
    </div>

    <div class="fs-tabs" role="tablist" aria-label="五步教程目录">
      <button v-for="(s, i) in ADVISOR_FIVE_STEPS" :key="s.key" type="button" role="tab"
              class="fs-tab" :class="{ active: i === idx }" :data-step="String(s.step)" :aria-selected="i === idx"
              @click="go(i)">{{ s.title }}</button>
    </div>

    <div v-if="current" class="fs-body" :data-active-step="String(current.step)">
      <h4 class="fs-title">{{ current.title }}（{{ current.key }}）</h4>
      <p class="fs-item"><b>学习目标：</b>{{ current.goal }}</p>
      <div class="fs-formula">{{ current.formula }}</div>
      <p class="fs-item"><b>本项目接口对应：</b><code>{{ current.apiHint }}</code></p>
      <p class="fs-item warn"><b>常见误区：</b>{{ current.pitfall }}</p>
      <p class="fs-item"><b>动手练习：</b>{{ current.exercise }}</p>
    </div>
  </MdCard>
</template>

<style scoped>
.five-steps { display: flex; flex-direction: column; gap: var(--space-3); margin-top: var(--space-4); }
.fs-head { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: var(--space-3); }
.fs-nav { display: flex; align-items: center; gap: var(--space-2); }
.fs-tabs { display: flex; gap: 6px; flex-wrap: wrap; }
.fs-tab {
  padding: 6px 12px; border-radius: var(--md-radius-full); border: 1px solid var(--md-outline);
  background: var(--md-surface-container-lowest); color: var(--text-primary); cursor: pointer; font-size: 12px; font-weight: 600;
}
.fs-tab.active { background: var(--md-primary); color: var(--md-on-primary, #fff); border-color: var(--md-primary); }
.fs-body { padding: 12px 14px; border-radius: var(--md-radius-m); background: var(--md-surface-container-low); display: flex; flex-direction: column; gap: 8px; }
.fs-title { margin: 0; font-size: 15px; }
.fs-item { margin: 0; font-size: 13px; line-height: 1.65; }
.fs-item.warn { color: var(--md-error); }
.fs-formula {
  padding: 8px 12px; border-radius: var(--md-radius-s); font-family: ui-monospace, Consolas, monospace; font-size: 12px;
  background: var(--md-surface-container-lowest); border: 1px solid var(--border-subtle); line-height: 1.6;
}
.muted { color: var(--text-muted); font-size: 12px; margin: 4px 0 0; }
</style>
