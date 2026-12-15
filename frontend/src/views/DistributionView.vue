<template>
  <div class="distribution-page">
    <PageHeader
      title="Посев: Пикабу и Яндекс Дзен"
      subtitle="Адаптация лучших материалов канала без мессенджерных эмодзи — с нативными заголовками, тегами и ссылкой на MAX"
    >
      <template #actions>
        <button type="button" class="btn-secondary btn-sm" :disabled="loading" @click="loadCandidates">
          Обновить список
        </button>
      </template>
    </PageHeader>

    <div class="toolbar-card panel-card">
      <label class="field-inline">
        <span>Канал-источник</span>
        <select v-model="selectedChannelId" class="select" @change="loadCandidates">
          <option :value="null">Все каналы</option>
          <option v-for="ch in channels" :key="ch.id" :value="ch.id">
            {{ ch.name }} ({{ ch.platform.toUpperCase() }})
          </option>
        </select>
      </label>

      <label class="field-inline grow">
        <span>Целевая ссылка в CTA</span>
        <input
          v-model="targetChannelUrl"
          type="url"
          class="input"
          placeholder="https://max.ru/se13343929_biz"
        />
      </label>
    </div>

    <p v-if="error" class="notice-banner notice-error">{{ error }}</p>
    <p v-if="toast" class="notice-banner notice-ok">{{ toast }}</p>

    <div v-if="loading && !candidates.length" class="empty-state">Загрузка лучших постов…</div>
    <div v-else-if="!candidates.length" class="empty-state">
      Подходящих опубликованных статей пока нет.
    </div>

    <div v-else class="studio-grid">
      <aside class="candidates-list panel-card">
        <div class="list-head">
          <span class="list-title">Лучшие посты по отклику ({{ candidates.length }})</span>
        </div>
        <div class="candidates-scroll">
          <button
            v-for="item in candidates"
            :key="item.post_id"
            type="button"
            class="candidate-item"
            :class="{ active: activePost?.post_id === item.post_id }"
            @click="selectCandidate(item)"
          >
            <div class="candidate-top">
              <span class="cat-pill">{{ item.category }}</span>
              <span v-if="item.has_adaptations" class="ready-pill">Готово</span>
            </div>
            <div class="candidate-title">{{ item.title }}</div>
            <div class="candidate-metrics">
              <span>{{ item.views }} просм.</span>
              <span v-if="item.button_clicks">· {{ item.button_clicks }} кликов</span>
              <span>· #{{ item.post_id }}</span>
            </div>
          </button>
        </div>
      </aside>

      <section v-if="activePost" class="editor-pane panel-card">
        <div class="editor-head">
          <div>
            <div class="editor-meta">
              Пост #{{ activePost.post_id }} · {{ activePost.channel_name }} ·
              {{ activePost.views }} просм. · {{ activePost.button_clicks }} кликов по кнопкам
            </div>
            <h2 class="editor-source-title">{{ activePost.title }}</h2>
          </div>
          <div class="editor-head-actions">
            <a
              v-if="activePost.cover_url"
              :href="activePost.cover_url"
              target="_blank"
              rel="noopener"
              download
              class="btn-secondary btn-sm"
            >
              Обложка
            </a>
            <button
              type="button"
              class="btn-primary btn-sm"
              :disabled="adapting"
              @click="runAdaptation(Boolean(activePost.has_adaptations))"
            >
              {{
                adapting
                  ? 'Готовлю адаптацию…'
                  : activePost.has_adaptations
                    ? 'Перегенерировать AI'
                    : 'Адаптировать под Пикабу и Дзен'
              }}
            </button>
          </div>
        </div>

        <div v-if="!form" class="empty-editor">
          <p class="source-preview">{{ activePost.source_excerpt }}…</p>
          <button
            type="button"
            class="btn-primary"
            :disabled="adapting"
            @click="runAdaptation(false)"
          >
            {{ adapting ? 'Генерация (~10–15 сек)…' : 'Сгенерировать версии для Пикабу и Дзена' }}
          </button>
        </div>

        <template v-else>
          <div class="platform-tabs">
            <button
              type="button"
              class="ptab"
              :class="{ active: activePlatform === 'pikabu' }"
              @click="activePlatform = 'pikabu'"
            >
              Пикабу
            </button>
            <button
              type="button"
              class="ptab"
              :class="{ active: activePlatform === 'dzen' }"
              @click="activePlatform = 'dzen'"
            >
              Яндекс Дзен
            </button>
          </div>

          <div class="copy-bar">
            <button type="button" class="btn-primary btn-sm" @click="copyFullArticle">
              Скопировать весь текст
            </button>
            <button type="button" class="btn-secondary btn-sm" @click="copyField(currentBlock.title, 'Заголовок')">
              Копировать заголовок
            </button>
            <button
              type="button"
              class="btn-secondary btn-sm"
              @click="copyField(currentBlock.tags.join(', '), 'Теги')"
            >
              Копировать теги
            </button>
            <button
              type="button"
              class="btn-ghost btn-sm ml-auto"
              :disabled="saving"
              @click="saveEdits"
            >
              {{ saving ? 'Сохранение…' : 'Сохранить правки' }}
            </button>
          </div>

          <div class="fields-stack">
            <label class="field-block">
              <span class="field-label">
                Заголовок ({{ currentBlock.title.length }} симв.)
              </span>
              <input v-model="currentBlock.title" type="text" class="input" />
            </label>

            <label class="field-block">
              <span class="field-label">
                Вводный лид ({{ currentBlock.lead.length }} симв.)
              </span>
              <textarea v-model="currentBlock.lead" rows="3" class="input" />
            </label>

            <label class="field-block">
              <span class="field-label">
                Основной текст Markdown ({{ currentBlock.body_markdown.length }} симв.)
              </span>
              <textarea v-model="currentBlock.body_markdown" rows="13" class="input mono-area" />
            </label>

            <label class="field-block">
              <span class="field-label">Нативная подпись (CTA со ссылкой на MAX)</span>
              <textarea v-model="currentBlock.cta" rows="2" class="input" />
            </label>

            <label class="field-block">
              <span class="field-label">Теги (через запятую)</span>
              <input
                :value="currentBlock.tags.join(', ')"
                type="text"
                class="input"
                @input="onTagsInput($event.target.value)"
              />
            </label>
          </div>
        </template>
      </section>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import PageHeader from '../components/layout/PageHeader.vue'
import { channelsApi, distributionApi } from '../api/index.js'

const channels = ref([])
const selectedChannelId = ref(null)
const targetChannelUrl = ref('https://max.ru/se13343929_biz')

const candidates = ref([])
const activePost = ref(null)
const activePlatform = ref('pikabu')
const form = ref(null)

const loading = ref(false)
const adapting = ref(false)
const saving = ref(false)
const error = ref('')
const toast = ref('')

const currentBlock = computed(() => {
  if (!form.value) return { title: '', lead: '', body_markdown: '', cta: '', tags: [] }
  return form.value[activePlatform.value]
})

function showToast(msg) {
  toast.value = msg
  setTimeout(() => {
    if (toast.value === msg) toast.value = ''
  }, 2600)
}

function hydrateForm(candidate) {
  if (!candidate?.adaptations) {
    form.value = null
    return
  }
  const ad = candidate.adaptations
  if (ad.channel_url) targetChannelUrl.value = ad.channel_url
  form.value = {
    pikabu: {
      title: ad.pikabu.title || '',
      lead: ad.pikabu.lead || '',
      body_markdown: ad.pikabu.body_markdown || '',
      cta: ad.pikabu.cta || '',
      tags: [...(ad.pikabu.tags || [])],
    },
    dzen: {
      title: ad.dzen.title || '',
      lead: ad.dzen.lead || '',
      body_markdown: ad.dzen.body_markdown || '',
      cta: ad.dzen.cta || '',
      tags: [...(ad.dzen.tags || [])],
    },
  }
}

function selectCandidate(item) {
  activePost.value = item
  hydrateForm(item)
}

async function loadChannels() {
  try {
    const { data } = await channelsApi.list()
    channels.value = data || []
    const paragraphMax = channels.value.find(
      (c) => c.platform === 'max' && c.name.toLowerCase().includes('параграф')
    )
    if (paragraphMax && selectedChannelId.value === null) {
      selectedChannelId.value = paragraphMax.id
    }
  } catch {
    // Non-fatal
  }
}

async function loadCandidates() {
  loading.value = true
  error.value = ''
  try {
    const params = { limit: 40 }
    if (selectedChannelId.value != null) params.channel_id = selectedChannelId.value
    const { data } = await distributionApi.candidates(params)
    candidates.value = data || []
    if (candidates.value.length) {
      const stillPresent = activePost.value
        ? candidates.value.find((c) => c.post_id === activePost.value.post_id)
        : null
      selectCandidate(stillPresent || candidates.value[0])
    } else {
      activePost.value = null
      form.value = null
    }
  } catch (e) {
    error.value = e?.response?.data?.detail || 'Не удалось загрузить список постов'
  } finally {
    loading.value = false
  }
}

async function runAdaptation(force = false) {
  if (!activePost.value) return
  adapting.value = true
  error.value = ''
  try {
    const { data } = await distributionApi.adapt(activePost.value.post_id, {
      force,
      channel_url: targetChannelUrl.value || null,
    })
    const idx = candidates.value.findIndex((c) => c.post_id === data.post_id)
    if (idx >= 0) candidates.value[idx] = data
    selectCandidate(data)
    showToast('Адаптации для Пикабу и Дзена готовы')
  } catch (e) {
    error.value = e?.response?.data?.detail || 'Ошибка генерации адаптации'
  } finally {
    adapting.value = false
  }
}

async function saveEdits() {
  if (!activePost.value || !form.value) return
  saving.value = true
  error.value = ''
  try {
    const { data } = await distributionApi.save(activePost.value.post_id, {
      channel_url: targetChannelUrl.value,
      pikabu: form.value.pikabu,
      dzen: form.value.dzen,
    })
    const idx = candidates.value.findIndex((c) => c.post_id === data.post_id)
    if (idx >= 0) candidates.value[idx] = data
    selectCandidate(data)
    showToast('Правки сохранены')
  } catch (e) {
    error.value = e?.response?.data?.detail || 'Не удалось сохранить правки'
  } finally {
    saving.value = false
  }
}

function onTagsInput(raw) {
  if (!form.value) return
  form.value[activePlatform.value].tags = raw
    .split(',')
    .map((t) => t.trim())
    .filter(Boolean)
}

async function copyField(text, label) {
  await navigator.clipboard.writeText(text || '')
  showToast(`${label} скопирован в буфер`)
}

async function copyFullArticle() {
  const b = currentBlock.value
  const divider = activePlatform.value === 'pikabu' ? '---' : '—'
  const parts = [b.lead?.trim(), b.body_markdown?.trim()].filter(Boolean)
  const full = b.cta?.trim()
    ? `${parts.join('\n\n')}\n\n${divider}\n\n${b.cta.trim()}`
    : parts.join('\n\n')
  await navigator.clipboard.writeText(full)
  showToast('Полный текст статьи скопирован')
}

onMounted(async () => {
  await loadChannels()
  await loadCandidates()
})
</script>

<style scoped>
.toolbar-card {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  padding: 14px 16px;
  margin-bottom: 16px;
  align-items: flex-end;
}
.field-inline {
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 12.5px;
  color: var(--text-secondary);
}
.field-inline.grow {
  flex: 1;
  min-width: 260px;
}
.notice-banner {
  padding: 10px 14px;
  border-radius: 8px;
  font-size: 13px;
  margin-bottom: 14px;
}
.notice-error {
  background: rgba(239, 68, 68, 0.14);
  color: #fca5a5;
  border: 1px solid rgba(239, 68, 68, 0.35);
}
.notice-ok {
  background: rgba(34, 197, 94, 0.14);
  color: #86efac;
  border: 1px solid rgba(34, 197, 94, 0.35);
}
.studio-grid {
  display: grid;
  grid-template-columns: 340px 1fr;
  gap: 16px;
  align-items: start;
}
@media (max-width: 980px) {
  .studio-grid {
    grid-template-columns: 1fr;
  }
}
.candidates-list {
  padding: 12px;
}
.list-head {
  padding: 4px 6px 10px;
  border-bottom: 1px solid var(--border-subtle, rgba(255, 255, 255, 0.08));
  margin-bottom: 8px;
}
.list-title {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-secondary);
}
.candidates-scroll {
  max-height: 72vh;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.candidate-item {
  text-align: left;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: inherit;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}
.candidate-item:hover {
  background: rgba(255, 255, 255, 0.04);
}
.candidate-item.active {
  background: rgba(79, 140, 255, 0.12);
  border-color: rgba(79, 140, 255, 0.45);
}
.candidate-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
}
.cat-pill {
  font-size: 11px;
  color: var(--text-secondary);
  background: rgba(255, 255, 255, 0.06);
  padding: 1px 7px;
  border-radius: 4px;
}
.ready-pill {
  font-size: 11px;
  color: #6ee7b7;
  background: rgba(16, 185, 129, 0.16);
  padding: 1px 7px;
  border-radius: 4px;
}
.candidate-title {
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.35;
  margin-bottom: 5px;
}
.candidate-metrics {
  font-size: 11.5px;
  color: var(--text-secondary);
}
.editor-pane {
  padding: 18px 20px;
}
.editor-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 14px;
  flex-wrap: wrap;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--border-subtle, rgba(255, 255, 255, 0.08));
}
.editor-meta {
  font-size: 12px;
  color: var(--text-secondary);
  margin-bottom: 4px;
}
.editor-source-title {
  font-size: 17px;
  font-weight: 650;
  margin: 0;
}
.editor-head-actions {
  display: flex;
  gap: 8px;
}
.empty-editor {
  padding: 24px 4px 10px;
}
.source-preview {
  color: var(--text-secondary);
  font-size: 13.5px;
  line-height: 1.55;
  margin-bottom: 16px;
  white-space: pre-line;
}
.platform-tabs {
  display: flex;
  gap: 8px;
  margin: 14px 0 12px;
}
.ptab {
  padding: 7px 16px;
  border-radius: 7px;
  font-size: 13px;
  font-weight: 600;
  border: 1px solid rgba(255, 255, 255, 0.1);
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}
.ptab.active {
  background: var(--accent, #4f8cff);
  border-color: var(--accent, #4f8cff);
  color: #fff;
}
.copy-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 14px;
}
.ml-auto {
  margin-left: auto;
}
.fields-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.field-block {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.field-label {
  font-size: 12px;
  color: var(--text-secondary);
  font-weight: 500;
}
.mono-area {
  line-height: 1.55;
  font-size: 13.5px;
}
</style>
