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

      <label class="field-inline">
        <span>Период</span>
        <select v-model="selectedDays" class="select" @change="loadCandidates">
          <option :value="null">За всё время</option>
          <option :value="30">За 30 дней</option>
          <option :value="14">За 14 дней</option>
          <option :value="7">За 7 дней</option>
        </select>
      </label>

      <label class="field-inline">
        <span>Учёт публикаций</span>
        <select v-model="publishedFilter" class="select">
          <option value="all">Все посты</option>
          <option value="hide_done">Скрыть выложенные везде</option>
          <option value="todo_pikabu">Не выложено на Пикабу</option>
          <option value="todo_dzen">Не выложено в Дзен</option>
          <option value="only_done">Уже выложенные</option>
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
    <div v-else-if="!filteredCandidates.length" class="empty-state">
      По выбранным фильтрам постов нет — смените период или фильтр «Учёт публикаций».
    </div>

    <div v-else class="studio-grid">
      <aside class="candidates-list panel-card">
        <div class="list-head">
          <span class="list-title">
            Лучшие посты по отклику ({{ filteredCandidates.length }}
            <template v-if="filteredCandidates.length !== candidates.length">
              из {{ candidates.length }}
            </template>)
          </span>
        </div>
        <div class="candidates-scroll">
          <button
            v-for="item in filteredCandidates"
            :key="item.post_id"
            type="button"
            class="candidate-item"
            :class="{
              active: activePost?.post_id === item.post_id,
              'fully-published': item.pikabu_published && item.dzen_published,
            }"
            @click="selectCandidate(item)"
          >
            <div class="candidate-top">
              <span class="cat-pill">{{ item.category }}</span>
              <div class="pills-row">
                <span v-if="item.pikabu_published" class="done-pill">Пикабу ✓</span>
                <span v-if="item.dzen_published" class="done-pill">Дзен ✓</span>
                <span
                  v-if="item.has_adaptations && !item.pikabu_published && !item.dzen_published"
                  class="ready-pill"
                >
                  Готово
                </span>
              </div>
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
                  ? `Готовлю адаптацию (${adaptSeconds} сек)…`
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
            {{
              adapting
                ? `Генерация (${adaptSeconds} сек, обычно 40–80 сек)…`
                : 'Сгенерировать версии для Пикабу и Дзена'
            }}
          </button>
        </div>

        <template v-else>
          <div class="platform-bar">
            <div class="platform-tabs">
              <button
                type="button"
                class="ptab"
                :class="{ active: activePlatform === 'pikabu' }"
                @click="activePlatform = 'pikabu'"
              >
                Пикабу
                <span v-if="activePost.pikabu_published" class="tab-check">✓</span>
              </button>
              <button
                type="button"
                class="ptab"
                :class="{ active: activePlatform === 'dzen' }"
                @click="activePlatform = 'dzen'"
              >
                Яндекс Дзен
                <span v-if="activePost.dzen_published" class="tab-check">✓</span>
              </button>
            </div>

            <div class="published-toggles">
              <label class="pub-check" :class="{ checked: activePost.pikabu_published }">
                <input
                  type="checkbox"
                  :checked="activePost.pikabu_published"
                  :disabled="togglingPub"
                  @change="togglePublished('pikabu', $event.target.checked)"
                />
                <span>Выложено на Пикабу</span>
              </label>

              <label class="pub-check" :class="{ checked: activePost.dzen_published }">
                <input
                  type="checkbox"
                  :checked="activePost.dzen_published"
                  :disabled="togglingPub"
                  @change="togglePublished('dzen', $event.target.checked)"
                />
                <span>Выложено в Дзен</span>
              </label>
            </div>
          </div>

          <div class="copy-bar">
            <button type="button" class="btn-primary btn-sm" @click="copyFullArticle">
              Скопировать весь текст
            </button>
            <button
              type="button"
              class="btn-secondary btn-sm"
              @click="copyField(currentBlock.title, 'Заголовок')"
            >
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
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import PageHeader from '../components/layout/PageHeader.vue'
import { channelsApi, distributionApi } from '../api/index.js'

const channels = ref([])
const selectedChannelId = ref(null)
const selectedDays = ref(null)
const publishedFilter = ref('all')
const targetChannelUrl = ref('https://max.ru/se13343929_biz')

const candidates = ref([])
const activePost = ref(null)
const activePlatform = ref('pikabu')
const form = ref(null)

const loading = ref(false)
const adapting = ref(false)
const adaptSeconds = ref(0)
const saving = ref(false)
const togglingPub = ref(false)
const error = ref('')
const toast = ref('')

let adaptClockId = null
let unmounted = false

const filteredCandidates = computed(() => {
  const mode = publishedFilter.value
  return candidates.value.filter((item) => {
    if (mode === 'hide_done') return !(item.pikabu_published && item.dzen_published)
    if (mode === 'todo_pikabu') return !item.pikabu_published
    if (mode === 'todo_dzen') return !item.dzen_published
    if (mode === 'only_done') return item.pikabu_published || item.dzen_published
    return true
  })
})

watch(filteredCandidates, (list) => {
  if (!list.length) {
    activePost.value = null
    form.value = null
    return
  }
  if (!activePost.value || !list.some((c) => c.post_id === activePost.value.post_id)) {
    selectCandidate(list[0])
  }
})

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
      published: Boolean(ad.pikabu.published),
      published_at: ad.pikabu.published_at || null,
    },
    dzen: {
      title: ad.dzen.title || '',
      lead: ad.dzen.lead || '',
      body_markdown: ad.dzen.body_markdown || '',
      cta: ad.dzen.cta || '',
      tags: [...(ad.dzen.tags || [])],
      published: Boolean(ad.dzen.published),
      published_at: ad.dzen.published_at || null,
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
    const params = { limit: 60 }
    if (selectedChannelId.value != null) params.channel_id = selectedChannelId.value
    if (selectedDays.value != null) params.days = selectedDays.value
    const { data } = await distributionApi.candidates(params)
    candidates.value = data || []
    if (filteredCandidates.value.length) {
      const stillPresent = activePost.value
        ? filteredCandidates.value.find((c) => c.post_id === activePost.value.post_id)
        : null
      selectCandidate(stillPresent || filteredCandidates.value[0])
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

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function applyAdaptedCandidate(postId, candidate) {
  const idx = candidates.value.findIndex((c) => c.post_id === postId)
  if (idx >= 0) candidates.value[idx] = candidate
  if (activePost.value?.post_id === postId) {
    selectCandidate(candidate)
  }
}

async function runAdaptation(force = false) {
  if (!activePost.value) return
  const targetPostId = activePost.value.post_id
  adapting.value = true
  adaptSeconds.value = 0
  error.value = ''
  if (adaptClockId) clearInterval(adaptClockId)
  adaptClockId = setInterval(() => {
    adaptSeconds.value += 1
  }, 1000)

  try {
    const { data: started } = await distributionApi.adaptAsync(targetPostId, {
      force,
      channel_url: targetChannelUrl.value || null,
    })
    if (started.status === 'completed' && started.candidate) {
      applyAdaptedCandidate(targetPostId, started.candidate)
      showToast('Адаптации для Пикабу и Дзена готовы')
      return
    }

    const deadline = Date.now() + 360_000
    while (!unmounted && Date.now() < deadline) {
      await sleep(2000)
      if (unmounted) return
      const { data: state } = await distributionApi.adaptStatus(targetPostId)
      if (state.status === 'completed' && state.candidate) {
        applyAdaptedCandidate(targetPostId, state.candidate)
        showToast('Адаптации для Пикабу и Дзена готовы')
        return
      }
      if (state.status === 'failed') {
        throw new Error(state.detail || 'Ошибка генерации адаптации')
      }
    }
    throw new Error('Превышено время ожидания генерации адаптации')
  } catch (e) {
    error.value = e?.response?.data?.detail || e?.message || 'Ошибка генерации адаптации'
  } finally {
    if (adaptClockId) {
      clearInterval(adaptClockId)
      adaptClockId = null
    }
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

async function togglePublished(platform, checked) {
  if (!activePost.value) return
  togglingPub.value = true
  error.value = ''
  try {
    const { data } = await distributionApi.setPublished(
      activePost.value.post_id,
      platform,
      checked
    )
    const idx = candidates.value.findIndex((c) => c.post_id === data.post_id)
    if (idx >= 0) candidates.value[idx] = data
    if (filteredCandidates.value.some((c) => c.post_id === data.post_id)) {
      selectCandidate(data)
    } else if (filteredCandidates.value.length) {
      selectCandidate(filteredCandidates.value[0])
    } else {
      activePost.value = null
      form.value = null
    }
    const label = platform === 'pikabu' ? 'Пикабу' : 'Яндекс Дзен'
    showToast(checked ? `Отмечено: выложено на ${label}` : `Отметка ${label} снята`)
  } catch (e) {
    error.value = e?.response?.data?.detail || 'Не удалось обновить статус публикации'
  } finally {
    togglingPub.value = false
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

onBeforeUnmount(() => {
  unmounted = true
  if (adaptClockId) {
    clearInterval(adaptClockId)
    adaptClockId = null
  }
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
  min-width: 240px;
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
  grid-template-columns: 350px 1fr;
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
  transition: background 0.15s, border-color 0.15s, opacity 0.15s;
}
.candidate-item:hover {
  background: rgba(255, 255, 255, 0.04);
}
.candidate-item.fully-published {
  opacity: 0.65;
}
.candidate-item.active {
  opacity: 1;
  background: rgba(79, 140, 255, 0.12);
  border-color: rgba(79, 140, 255, 0.45);
}
.candidate-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
}
.pills-row {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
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
  color: #93c5fd;
  background: rgba(59, 130, 246, 0.16);
  padding: 1px 7px;
  border-radius: 4px;
}
.done-pill {
  font-size: 11px;
  color: #6ee7b7;
  background: rgba(16, 185, 129, 0.18);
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
.platform-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin: 14px 0 12px;
}
.platform-tabs {
  display: flex;
  gap: 8px;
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
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.ptab.active {
  background: var(--accent, #4f8cff);
  border-color: var(--accent, #4f8cff);
  color: #fff;
}
.tab-check {
  font-size: 11.5px;
  color: #86efac;
}
.published-toggles {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}
.pub-check {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12.5px;
  color: var(--text-secondary);
  padding: 5px 10px;
  border-radius: 7px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  cursor: pointer;
  user-select: none;
}
.pub-check.checked {
  color: #6ee7b7;
  border-color: rgba(16, 185, 129, 0.4);
  background: rgba(16, 185, 129, 0.12);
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
