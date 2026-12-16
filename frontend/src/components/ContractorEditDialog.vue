<template>
  <v-dialog :model-value="modelValue" max-width="780" persistent scrollable :fullscreen="mobile"
    @update:model-value="emit('update:modelValue', $event)">
    <v-card class="dialog-card">
      <v-card-title class="dialog-title">
        <v-icon :icon="editId || contractorId ? 'mdi-pencil-outline' : 'mdi-plus-circle-outline'" color="primary" class="mr-2" />
        {{ editId || contractorId ? 'Редактировать контрагента' : 'Добавить контрагента' }}
        <v-btn icon="mdi-close" variant="text" size="small" class="ml-auto" @click="close" />
      </v-card-title>
      <v-divider />
      <v-card-text class="pt-4" style="max-height:75vh">
        <v-progress-linear v-if="loadingContractor" indeterminate color="primary" class="mb-3" />
        <v-alert
          v-if="existingContractor"
          type="info"
          density="compact"
          class="mb-2"
        >
          Контрагент с таким ИНН уже существует в базе:
          <strong>{{ existingContractor.name }}</strong>
          <template #append>
            <v-btn size="small" color="primary" variant="tonal" @click="openExistingContractor">
              Открыть карточку
            </v-btn>
          </template>
        </v-alert>
        <v-form ref="formRef">
          <div class="section-label">Загрузить из файла</div>
          <div class="mb-4 pa-3 rounded" style="background:rgba(0,0,0,0.03)">
            <v-alert type="info" variant="tonal" density="compact" class="mb-3" icon="mdi-information-outline">
              <div class="text-body-2">
                <strong>Форматы:</strong> Excel (.xlsx, .xls), Word (.docx), PDF<br>
                <strong>Данные:</strong> система автоматически извлечёт реквизиты из карточки контрагента
              </div>
            </v-alert>
            <FileDropZone v-model="contractorCardFile" accept=".xlsx,.xls,.pdf,.docx,.doc"
              hint="Excel, Word, PDF — карточка реквизитов" class="mb-2" />
            <v-btn v-if="contractorCardFile" variant="tonal" color="primary" size="small" :loading="contractorCardImporting"
              @click="importFromCardFile">Заполнить поля из файла</v-btn>
          </div>

          <div class="section-label">Основные данные</div>
          <v-row dense class="mb-0">
            <v-col cols="12" sm="5">
              <div class="inn-search-wrap">
                <v-text-field
                  v-model="form.inn"
                  label="ИНН или поиск по названию"
                  placeholder="ИНН или название (напр. ВСКС)"
                  variant="outlined"
                  density="compact"
                  hide-details="auto"
                  clearable
                  autocomplete="off"
                  :rules="innRules"
                  :loading="dbSearchLoading"
                  @update:model-value="onInnOrSearchInput"
                  @focus="onInnFocus"
                  @blur="onInnBlur"
                  @keydown.esc="dbMenuOpen = false"
                >
                  <template #append-inner>
                    <v-icon
                      v-if="dbSearchResults.length > 0 && !dbMenuOpen"
                      icon="mdi-chevron-down"
                      size="18"
                      class="cursor-pointer"
                      title="Показать найденные в базе организации"
                      @click.stop="dbMenuOpen = true"
                    />
                  </template>
                </v-text-field>
                <v-menu
                  v-model="dbMenuOpen"
                  activator="parent"
                  :open-on-click="false"
                  :close-on-content-click="false"
                  location="bottom start"
                  max-height="300"
                  :min-width="340"
                  :max-width="520"
                >
                  <v-card v-if="dbSearchResults.length > 0 || dbSearchEmpty" elevation="6">
                    <v-list density="compact" lines="two">
                      <v-list-subheader v-if="dbSearchResults.length > 0" class="text-caption">
                        Найдено в базе ({{ dbSearchResults.length }}) — выберите для подстановки
                      </v-list-subheader>
                      <v-list-item
                        v-for="item in dbSearchResults"
                        :key="item.id"
                        @click="selectDbContractor(item)"
                      >
                        <v-list-item-title class="text-body-2 font-weight-medium" style="white-space:normal">
                          {{ item.name }}
                        </v-list-item-title>
                        <v-list-item-subtitle class="text-caption">
                          {{ formatDbSearchSubtitle(item) }}
                        </v-list-item-subtitle>
                      </v-list-item>
                      <v-list-item v-if="dbSearchEmpty && !dbSearchLoading" disabled>
                        <v-list-item-title class="text-caption text-medium-emphasis" style="white-space:normal">
                          В базе не найдено.
                          {{ isValidInn ? 'Нажмите «Заполнить на основании ИНН» для поиска в ЕГРЮЛ.' : 'Уточните название или введите ИНН (10/12 цифр).' }}
                        </v-list-item-title>
                      </v-list-item>
                    </v-list>
                  </v-card>
                </v-menu>
              </div>
            </v-col>
            <v-col cols="6" sm="3">
              <v-text-field v-model="form.kpp" label="КПП" variant="outlined" density="compact" hide-details />
            </v-col>
            <v-col cols="6" sm="4">
              <v-text-field v-model="form.ogrn" label="ОГРН" variant="outlined" density="compact" hide-details />
            </v-col>
          </v-row>
          <v-row dense class="mb-0 mt-2">
            <v-col cols="3">
              <v-text-field v-model="form.okpo" label="ОКПО" variant="outlined" density="compact" hide-details />
            </v-col>
            <v-col cols="4">
              <v-text-field v-model="form.okved" label="ОКВЭД (осн.)" variant="outlined" density="compact" hide-details />
            </v-col>
            <v-col cols="5">
              <v-text-field v-model="form.registration_date" label="Дата регистрации" type="date" variant="outlined" density="compact" hide-details />
            </v-col>
          </v-row>
          <div class="d-flex flex-wrap align-center ga-2 mt-2 mb-2">
            <v-btn
              variant="tonal" color="primary" size="small"
              prepend-icon="mdi-database-search-outline"
              :loading="fnsLoading"
              :disabled="!isValidInn"
              @click="lookupFns(false)"
            >
              Заполнить на основании ИНН
            </v-btn>
            <v-btn
              v-if="lastLookupSource === 'local' && isValidInn"
              variant="text" color="primary" size="small"
              prepend-icon="mdi-refresh"
              :loading="fnsLoading"
              @click="lookupFns(true)"
            >
              Обновить из ЕГРЮЛ
            </v-btn>
          </div>
          <v-alert v-if="fnsMessage" :type="fnsMessageType" variant="tonal" density="compact" class="mb-2 text-caption" closable @click:close="fnsMessage = ''">
            {{ fnsMessage }}
          </v-alert>
          <v-select
            v-model="form.org_type"
            :items="['Юр.лицо', 'ИП', 'Самозанятый', 'Физ.лицо']"
            label="Форма организации"
            variant="outlined"
            density="compact"
            clearable
            hide-details
            class="mb-2"
          />
          <template v-if="isInn12 && editId">
            <v-btn
              variant="tonal" color="primary" size="small" class="mb-2"
              prepend-icon="mdi-account-search-outline"
              :loading="npdCheckLoading"
              @click="checkNpdStatus"
            >
              Проверить в реестре самозанятых
            </v-btn>
            <div class="text-caption text-medium-emphasis mb-2">
              ИНН из 12 цифр — может быть ИП или самозанятым. Для самозанятых
              документы печатают освобождение от НДС автоматически, если тип
              организации отмечен «Самозанятый».
            </div>
          </template>
          <v-alert v-if="npdCheckMessage" :type="npdCheckMessageType" variant="tonal" density="compact" class="mb-2 text-caption" closable @click:close="npdCheckMessage = ''">
            {{ npdCheckMessage }}
          </v-alert>
          <v-text-field
            v-model="form.name"
            label="Краткое наименование *"
            variant="outlined"
            density="compact"
            :rules="[v => !!v || 'Обязательное поле']"
            class="mb-2"
            hide-details="auto"
          />
          <v-text-field
            v-model="form.full_name"
            label="Полное наименование"
            variant="outlined"
            density="compact"
            class="mb-3"
            hide-details
          />
          <div class="section-label mt-4">Юридический адрес (адрес местонахождения)</div>
          <AddressPartsFields v-model="addressPartsModel" class="mb-2" />
          <v-textarea
            :model-value="form.address"
            label="Адрес целиком (собирается из частей выше)"
            variant="outlined" density="compact" rows="2" class="mt-2" hide-details
            readonly
            hint="Собирается автоматически из полей выше. Чтобы изменить — правьте поля выше."
            persistent-hint
          />
          <v-textarea v-model="form.postal_address" label="Почтовый адрес" variant="outlined" density="compact" rows="2" class="mt-3" hide-details />

          <div class="section-label mt-4">Подписант</div>
          <v-text-field v-model="form.signatory_position" label="Должность подписанта" variant="outlined" density="compact" hide-details class="mb-2" />
          <v-row dense class="mb-3">
            <v-col cols="4">
              <v-text-field v-model="form.signatory_last_name" label="Фамилия" variant="outlined" density="compact" hide-details />
            </v-col>
            <v-col cols="4">
              <v-text-field v-model="form.signatory_first_name" label="Имя" variant="outlined" density="compact" hide-details />
            </v-col>
            <v-col cols="4">
              <v-text-field v-model="form.signatory_middle_name" label="Отчество" variant="outlined" density="compact" hide-details />
            </v-col>
          </v-row>
          <v-text-field v-model="form.signatory_basis" label="На основании чего действует" variant="outlined" density="compact" hide-details
            placeholder="Устава, доверенности №..." />

          <div class="section-label mt-4">Контакты</div>
          <v-row dense class="mb-3">
            <v-col cols="6">
              <v-text-field
                :model-value="formatPhoneRu(form.org_phone)"
                @update:model-value="form.org_phone = unformatPhone($event)"
                label="Телефон организации" variant="outlined" density="compact" hide-details
                placeholder="8-999-999-99-99"
              />
            </v-col>
            <v-col cols="6">
              <v-text-field v-model="form.org_email" label="Email организации" variant="outlined" density="compact" hide-details />
            </v-col>
          </v-row>
          <v-text-field v-model="form.website" label="Сайт организации" variant="outlined" density="compact" class="mt-2 mb-2" hide-details placeholder="https://..." />
          <v-text-field v-model="form.contact_person" label="Контактное лицо" variant="outlined" density="compact" class="mb-3" hide-details />
          <v-row dense>
            <v-col cols="6">
              <v-text-field
                :model-value="formatPhoneRu(form.phone)"
                @update:model-value="form.phone = unformatPhone($event)"
                label="Телефон контактного лица" variant="outlined" density="compact" hide-details
                placeholder="8-999-999-99-99"
              />
            </v-col>
            <v-col cols="6">
              <v-text-field v-model="form.email" label="Email контактного лица" variant="outlined" density="compact" hide-details />
            </v-col>
          </v-row>

          <div class="section-label mt-4">Банковские реквизиты</div>
          <v-text-field v-model="form.settlement_account" label="Расчётный счёт (р/с)" variant="outlined" density="compact" class="mb-3" hide-details maxlength="20" />
          <v-text-field v-model="form.bank_name" label="Банк (наименование)" variant="outlined" density="compact" class="mb-3" hide-details
            placeholder="в ПАО «Сбербанк»..." />
          <v-row dense>
            <v-col cols="6">
              <v-text-field v-model="form.bik" label="БИК" variant="outlined" density="compact" hide-details maxlength="9" />
            </v-col>
            <v-col cols="6">
              <v-text-field v-model="form.correspondent_account" label="Корр. счёт (к/с)" variant="outlined" density="compact" hide-details maxlength="20" />
            </v-col>
          </v-row>
          <v-row dense class="mt-2">
            <v-col cols="6">
              <v-text-field v-model="form.treasury_account" label="Казначейский счёт" variant="outlined" density="compact" hide-details maxlength="30" />
            </v-col>
            <v-col cols="6">
              <v-text-field v-model="form.single_treasury_account" label="Единый казначейский счёт" variant="outlined" density="compact" hide-details maxlength="30" />
            </v-col>
          </v-row>
          <v-text-field v-model="form.personal_account" label="Лицевой счёт" variant="outlined" density="compact" class="mt-2" hide-details maxlength="30" />
          <v-textarea v-model="form.bank_details" label="Банковские реквизиты (свободное поле)" variant="outlined" density="compact" rows="2" class="mt-3" hide-details />

          <template v-if="form.org_type === 'Физ.лицо' && !canViewContractorPii">
            <div class="section-label mt-4">Реквизиты физ.лица (ГПХ)</div>
            <v-alert type="info" variant="tonal" density="compact" class="mb-2">
              Нет доступа к паспортным данным. Эти поля видят и редактируют
              только пользователи с правом на раздел «Договоры».
            </v-alert>
          </template>
          <template v-if="form.org_type === 'Физ.лицо' && canViewContractorPii">
            <div class="section-label mt-4">Реквизиты физ.лица (ГПХ)</div>
            <v-row dense class="mb-2">
              <v-col cols="4">
                <v-text-field v-model="form.passport_series" label="Серия паспорта" variant="outlined" density="compact" hide-details maxlength="4" placeholder="1234" />
              </v-col>
              <v-col cols="8">
                <v-text-field v-model="form.passport_number" label="Номер паспорта" variant="outlined" density="compact" hide-details maxlength="6" placeholder="567890" />
              </v-col>
            </v-row>
            <v-textarea v-model="form.passport_issuer" label="Кем выдан" variant="outlined" density="compact" rows="2" class="mb-2" hide-details />
            <v-row dense class="mb-2">
              <v-col cols="6">
                <v-text-field v-model="form.passport_issued_date" label="Дата выдачи паспорта" type="date" variant="outlined" density="compact" hide-details />
              </v-col>
              <v-col cols="6">
                <v-text-field v-model="form.birth_date" label="Дата рождения" type="date" variant="outlined" density="compact" hide-details />
              </v-col>
            </v-row>
            <v-text-field v-model="form.snils" label="СНИЛС" variant="outlined" density="compact" class="mb-2" hide-details maxlength="14" placeholder="000-000-000 00" />
            <v-textarea v-model="form.registration_address" label="Адрес регистрации" variant="outlined" density="compact" rows="2" class="mb-2" hide-details />
          </template>

          <div class="section-label mt-4">Категории товаров</div>
          <v-combobox
            v-model="form.manual_product_categories"
            :items="categoryOptions"
            label="Категории товаров / услуг"
            variant="outlined"
            density="compact"
            multiple
            chips
            closable-chips
            clearable
            hide-details
            hint="Введите категорию и нажмите Enter. Выберите «Все» для всех категорий."
            persistent-hint
            :disabled="form.manual_product_categories?.includes('Все')"
          />
          <v-checkbox
            v-model="allCategoriesToggle"
            label="Все категории"
            density="compact"
            hide-details
            color="teal"
            class="mt-1"
          />
        </v-form>
      </v-card-text>
      <v-divider />
      <v-card-actions class="px-4 pb-4">
        <v-spacer />
        <v-btn variant="text" @click="close">Отмена</v-btn>
        <v-btn color="primary" :loading="saving" @click="save">Сохранить</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <ContractorEgrulDiffDialog
    v-model="egrulDiffDialog"
    :mobile="mobile"
    :source-label="egrulDiffSourceLabel"
    :items="egrulDiffItems"
    @apply="applyEgrulDiff"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useDisplay } from 'vuetify'
import FileDropZone from '@/components/FileDropZone.vue'
import AddressPartsFields from '@/components/address/AddressPartsFields.vue'
import ContractorEgrulDiffDialog from '@/components/contractors/ContractorEgrulDiffDialog.vue'
import { formatPhoneRu, unformatPhone } from '@/utils/phoneFormat'
import { useAuthStore } from '@/stores/auth'
import { type ContractorFull, formatDbSearchSubtitle } from '@/composables/contractors/contractorEditTypes'
import { useContractorEditForm } from '@/composables/contractors/useContractorEditForm'

const { mobile } = useDisplay()
const authStore = useAuthStore()
const canViewContractorPii = computed(() => authStore.hasTab('contracts'))

const props = defineProps<{
  modelValue: boolean
  contractorId: number | null
  prefillInn?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'saved', contractor: ContractorFull): void
}>()

const {
  saving, fnsLoading, fnsMessage, fnsMessageType, existingContractor, lastLookupSource,
  loadingContractor, formRef, editId, form,
  dbSearchResults, dbSearchLoading, dbSearchEmpty, dbMenuOpen,
  npdCheckLoading, npdCheckMessage, npdCheckMessageType,
  egrulDiffDialog, egrulDiffSourceLabel, egrulDiffItems,
  contractorCardFile, contractorCardImporting,
  isValidInn, isInn12, innRules,
  addressPartsModel, categoryOptions, allCategoriesToggle,
  onInnOrSearchInput, onInnFocus, onInnBlur, selectDbContractor,
  lookupFns, applyEgrulDiff, checkNpdStatus, importFromCardFile,
  openExistingContractor, save, close,
} = useContractorEditForm(props, emit)
</script>

<style scoped>
.dialog-title {
  display: flex;
  align-items: center;
  font-size: 16px !important;
  font-weight: 600 !important;
  padding: 16px 20px !important;
}
.section-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--crm-text-muted);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  margin-bottom: 8px;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--crm-border);
}
.inn-search-wrap {
  position: relative;
}
</style>
