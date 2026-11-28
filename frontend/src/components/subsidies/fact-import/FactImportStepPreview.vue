<template>
  <div class="fact-import-step-preview">
    <!-- Оповещение об аудите соответствия платёжных реквизитов выписке -->
    <FactImportStatementAuditAlert :audit="statementAudit" />

    <slot />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useFactImport } from '@/composables/subsidies/useFactImport'
import FactImportStatementAuditAlert from './FactImportStatementAuditAlert.vue'

const { factImport } = useFactImport()
const statementAudit = computed(() => factImport.preview?.statement_audit ?? null)
</script>
