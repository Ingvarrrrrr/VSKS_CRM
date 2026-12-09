<template>
  <Teleport to="body">
    <div class="toast-container">
      <TransitionGroup name="toast">
        <div
          v-for="toast in toasts"
          :key="toast.id"
          class="toast-item"
          :class="'toast-' + toast.type"
        >
          <v-icon :icon="iconMap[toast.type]" size="20" class="toast-icon" />
          <div class="toast-text">
            <div>{{ toast.text }}</div>
            <!-- Владелец (пакет 2, 22.10.2026): ссылки под текстом (например,
                 номера закупок в предупреждении о дубле) — единственное место
                 рендера toast.links (см. useToast.ts). -->
            <div v-if="toast.links && toast.links.length" class="toast-links">
              <button
                v-for="(l, li) in toast.links"
                :key="li"
                type="button"
                class="toast-btn toast-link"
                @click="goToLink(l.to)"
              >{{ l.label }}</button>
            </div>
          </div>
          <div class="toast-actions">
            <button
              v-if="toast.actionText"
              type="button"
              class="toast-btn toast-btn-action"
              @click="handleAction(toast)"
            >{{ toast.actionText }}</button>
            <button
              type="button"
              class="toast-btn toast-btn-close"
              @click="removeToast(toast.id)"
            >Закрыть</button>
          </div>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { useToast, type Toast } from '../composables/useToast'

const { toasts, removeToast } = useToast()
const router = useRouter()

const iconMap: Record<string, string> = {
  success: 'mdi-check-circle',
  error: 'mdi-alert-circle',
  info: 'mdi-information',
  warning: 'mdi-alert',
}

function handleAction(toast: Toast | Record<string, any>) {
  toast.onAction?.()
  removeToast(toast.id)
}

function goToLink(to: string) {
  router.push(to)
}
</script>

<style scoped>
.toast-container {
  position: fixed;
  top: 56px;
  right: 20px;
  z-index: 210000;
  display: flex;
  flex-direction: column;
  gap: 8px;
  pointer-events: none;
  max-width: 420px;
}

.toast-item {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border-radius: 10px;
  backdrop-filter: blur(12px);
  box-shadow: 0 8px 32px rgba(0,0,0,0.18);
  pointer-events: all;
  font-size: 14px;
  font-weight: 500;
  min-width: 280px;
  max-width: 100%;
  border: 1px solid rgba(255,255,255,0.15);
}

.toast-success {
  background: linear-gradient(135deg, rgba(34,197,94,0.92), rgba(22,163,74,0.92));
  color: white;
}
.toast-error {
  background: linear-gradient(135deg, rgba(239,68,68,0.92), rgba(220,38,38,0.92));
  color: white;
}
.toast-info {
  background: linear-gradient(135deg, rgba(59,130,246,0.92), rgba(37,99,235,0.92));
  color: white;
}
.toast-warning {
  background: linear-gradient(135deg, rgba(245,158,11,0.92), rgba(217,119,6,0.92));
  color: white;
}

.toast-icon { flex-shrink: 0; margin-top: 1px; }
.toast-text {
  flex: 1 1 180px;
  min-width: 0;
  white-space: pre-line;
  overflow-wrap: break-word;
  word-break: break-word;
  padding-top: 1px;
}
.toast-links { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.toast-link { background: rgba(255,255,255,0.22); text-decoration: underline; }
.toast-link:hover { background: rgba(255,255,255,0.36); }

.toast-actions {
  flex-shrink: 0;
  max-width: 100%;
  margin-left: auto;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 4px;
}

.toast-btn {
  border: none;
  background: rgba(255,255,255,0.18);
  color: inherit;
  font: inherit;
  font-weight: 600;
  font-size: 12px;
  line-height: 1.25;
  padding: 6px 10px;
  border-radius: 6px;
  cursor: pointer;
  max-width: 100%;
  white-space: normal;
  text-align: center;
  transition: background 0.15s;
}
.toast-btn:hover { background: rgba(255,255,255,0.32); }
.toast-btn-action { background: rgba(255,255,255,0.28); }
.toast-btn-action:hover { background: rgba(255,255,255,0.42); }

@media (max-width: 600px) {
  .toast-container {
    top: 52px;
    left: 12px;
    right: 12px;
    max-width: none;
  }
  .toast-item {
    min-width: 0;
    width: 100%;
  }
  .toast-text {
    flex: 1 1 calc(100% - 34px);
    min-width: 0;
  }
  .toast-actions {
    flex: 0 0 100%;
    flex-direction: row;
    flex-wrap: wrap;
    justify-content: flex-end;
    align-items: center;
    gap: 6px;
    margin-left: 0;
    padding-left: 30px;
  }
}

/* TransitionGroup animations */
.toast-enter-active {
  animation: toast-in 0.35s cubic-bezier(0.22, 1, 0.36, 1);
}
.toast-leave-active {
  animation: toast-out 0.25s cubic-bezier(0.22, 1, 0.36, 1) forwards;
}
.toast-move {
  transition: transform 0.3s cubic-bezier(0.22, 1, 0.36, 1);
}

@keyframes toast-in {
  from {
    opacity: 0;
    transform: translateX(100px) scale(0.9);
  }
  to {
    opacity: 1;
    transform: translateX(0) scale(1);
  }
}
@keyframes toast-out {
  from {
    opacity: 1;
    transform: translateX(0) scale(1);
  }
  to {
    opacity: 0;
    transform: translateX(100px) scale(0.8);
  }
}
</style>
