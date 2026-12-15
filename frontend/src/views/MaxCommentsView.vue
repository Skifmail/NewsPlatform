<template>
  <div class="comments-page">
    <PageHeader
      title="Комментарии MAX"
      subtitle="Получение комментариев к постам в каналах MAX, ручные ответы с сайта, ИИ-генератор черновиков и автоответчик"
    >
      <template #actions>
        <button
          type="button"
          class="btn-secondary btn-sm"
          :disabled="syncing || loading"
          @click="syncWithMax(false)"
        >
          {{ syncing ? 'Синхронизация с MAX…' : 'Синхронизировать с MAX' }}
        </button>
      </template>
    </PageHeader>

    <div class="mode-card panel-card">
      <div class="mode-left">
        <div class="mode-title-row">
          <span class="mode-heading">Режим работы с новыми комментариями:</span>
          <span
            class="status-chip"
            :class="settings.auto_reply_enabled ? 'chip-auto' : 'chip-manual'"
          >
            {{
              settings.auto_reply_enabled
                ? 'Автоответ ИИ включён'
                : 'Ручной режим (автоответ выключен)'
            }}
          </span>
          <span
            class="webhook-chip"
            :class="settings.webhook_subscribed ? 'wh-ok' : 'wh-warn'"
          >
            {{
              settings.webhook_subscribed
                ? 'Webhook MAX активен'
                : 'Webhook подключится при синхронизации'
            }}
          </span>
        </div>
        <p class="mode-desc">
          <template v-if="settings.auto_reply_enabled">
            ИИ сам анализирует каждый новый комментарий в канале MAX, отсеивает спам и троллинг и
            публикует живой ответ по фактуре поста{{
              settings.bot_name ? ` от имени «${settings.bot_name}»` : ''
            }}. Вы в любой момент можете переключить тумблер обратно в ручной режим.
          </template>
          <template v-else>
            Автоматическая отправка отключена. Все комментарии приходят сюда — вы можете сгенерировать
            ответ через ИИ одной кнопкой, при желании поправить текст и отправить вручную.
          </template>
        </p>
      </div>

      <div class="mode-controls">
        <div class="mode-segmented" role="group" aria-label="Выбор режима ответов">
          <button
            type="button"
            class="seg-btn"
            :class="{ active: !settings.auto_reply_enabled }"
            :disabled="savingSettings"
            @click="setAutoReplyMode(false)"
          >
            Ручной ответ
          </button>
          <button
            type="button"
            class="seg-btn seg-auto"
            :class="{ active: settings.auto_reply_enabled }"
            :disabled="savingSettings"
            @click="setAutoReplyMode(true)"
          >
            Автоответ ИИ
          </button>
        </div>

        <label class="field-inline">
          <span>Тон автоответа ИИ</span>
          <select
            v-model="settings.auto_reply_tone"
            class="select select-sm"
            :disabled="savingSettings"
            @change="saveSettings()"
          >
            <option value="editorial">Живой диалог (с иронией)</option>
            <option value="witty">Остроумно / с шуткой</option>
            <option value="friendly">Тепло поддержать беседу</option>
            <option value="factual">Спокойно по делу</option>
          </select>
        </label>
      </div>
    </div>

    <div class="toolbar-card panel-card">
      <div class="filter-tabs">
        <button
          v-for="tab in statusTabs"
          :key="tab.value"
          type="button"
          class="filter-tab"
          :class="{ active: statusFilter === tab.value }"
          @click="changeStatusFilter(tab.value)"
        >
          {{ tab.label }}
          <span v-if="tab.count != null" class="tab-count">{{ tab.count }}</span>
        </button>
      </div>

      <label class="field-inline">
        <span>Канал MAX</span>
        <select v-model="selectedChannelId" class="select select-sm" @change="loadComments">
          <option :value="null">Все каналы MAX</option>
          <option v-for="ch in maxChannels" :key="ch.id" :value="ch.id">
            {{ ch.name }}
          </option>
        </select>
      </label>
    </div>

    <div v-if="error" class="notice-banner notice-error">{{ error }}</div>
    <div v-if="toast" class="notice-banner notice-ok">{{ toast }}</div>

    <div class="studio-grid">
      <section class="panel-card comments-list-panel">
        <div class="list-head">
          <span class="list-title">
            {{ loading ? 'Загрузка комментариев…' : `Комментариев: ${comments.length}` }}
          </span>
        </div>

        <div v-if="!loading && comments.length === 0" class="empty-state">
          Комментариев в этом фильтре пока нет. Нажмите «Синхронизировать с MAX», чтобы подтянуть
          обсуждения последних постов.
        </div>

        <div class="comments-scroll">
          <button
            v-for="item in comments"
            :key="item.id"
            type="button"
            class="comment-card-item"
            :class="{
              active: activeComment?.id === item.id,
              replied: item.status === 'replied',
              ignored: item.status === 'ignored',
            }"
            @click="selectComment(item)"
          >
            <div class="item-top">
              <span class="author-name">{{ item.sender_name }}</span>
              <span class="item-badge" :class="badgeClass(item)">
                {{ badgeLabel(item) }}
              </span>
            </div>
            <div class="item-comment-preview">
              {{ item.text || '(без текста)' }}
            </div>
            <div class="item-meta">
              <span class="meta-post">{{ item.post_title }}</span>
              <span class="meta-date">{{ formatDate(item.comment_created_at) }}</span>
            </div>
          </button>
        </div>
      </section>

      <section class="panel-card detail-panel">
        <div v-if="!activeComment" class="empty-state">
          Выберите комментарий слева, чтобы посмотреть контекст поста, сгенерировать ответ через ИИ
          или ответить вручную.
        </div>

        <template v-else>
          <div class="post-context-box">
            <div class="post-context-top">
              <div>
                <span class="post-channel-tag">{{ activeComment.channel_name }}</span>
                <span v-if="activeComment.processed_post_id" class="post-id-tag">
                  Пост #{{ activeComment.processed_post_id }}
                </span>
              </div>
              <a
                v-if="activeComment.post_url"
                :href="activeComment.post_url"
                target="_blank"
                rel="noopener"
                class="post-link"
              >
                Открыть пост в MAX ↗
              </a>
            </div>
            <h3 class="post-context-title">{{ activeComment.post_title }}</h3>
            <p v-if="activeComment.post_excerpt" class="post-context-excerpt">
              {{ activeComment.post_excerpt }}…
            </p>
          </div>

          <div
            v-if="activeComment.thread_comments && activeComment.thread_comments.length > 1"
            class="thread-history-box"
          >
            <div class="thread-history-head">
              Вся дискуссия под этим постом ({{ activeComment.thread_comments.length }}):
              <span class="thread-history-sub">ИИ учитывает всю переписку ниже при ответе</span>
            </div>
            <div class="thread-history-list">
              <div
                v-for="msg in activeComment.thread_comments"
                :key="`${msg.id}-${msg.comment_mid}`"
                class="thread-msg"
                :class="{
                  'thread-msg-own': msg.is_own_reply,
                  'thread-msg-current': msg.id === activeComment.id,
                }"
              >
                <div class="thread-msg-meta">
                  <span class="thread-msg-author">{{ msg.sender_name }}</span>
                  <span class="thread-msg-time">{{ formatDate(msg.created_at) }}</span>
                </div>
                <div class="thread-msg-text">{{ msg.text }}</div>
              </div>
            </div>
          </div>

          <div class="reader-comment-box">
            <div class="reader-head">
              <div class="reader-identity">
                <div class="avatar-circle">{{ avatarInitial(activeComment.sender_name) }}</div>
                <div>
                  <div class="reader-name">{{ activeComment.sender_name }}</div>
                  <div class="reader-time">{{ formatDate(activeComment.comment_created_at) }}</div>
                </div>
              </div>

              <div class="moderation-actions">
                <button
                  type="button"
                  class="btn-ghost btn-sm"
                  :disabled="moderating"
                  @click="toggleIgnoreActive"
                >
                  {{
                    activeComment.status === 'ignored'
                      ? 'Вернуть во входящие'
                      : 'Не требует ответа'
                  }}
                </button>
                <button
                  type="button"
                  class="btn-danger-ghost btn-sm"
                  :disabled="moderating"
                  @click="confirmDeleteComment"
                >
                  Удалить в MAX
                </button>
              </div>
            </div>

            <div v-if="activeComment.parent_text" class="parent-quote">
              В ответ на: «{{ activeComment.parent_text }}»
            </div>

            <div class="reader-text">{{ activeComment.text }}</div>

            <div v-if="activeComment.auto_reply_error" class="auto-skip-note">
              {{ activeComment.auto_reply_error }}
            </div>
          </div>

          <div v-if="activeComment.reply_text" class="sent-reply-box">
            <div class="sent-reply-head">
              <span class="sent-reply-badge">
                {{
                  activeComment.reply_mode === 'auto'
                    ? 'Отвечено автоматически ИИ'
                    : 'Отвечено с платформы'
                }}
              </span>
              <span v-if="activeComment.replied_at" class="sent-reply-time">
                {{ formatDate(activeComment.replied_at) }}
              </span>
            </div>
            <div class="sent-reply-text">{{ activeComment.reply_text }}</div>
          </div>

          <div class="composer-box">
            <div class="ai-generator-bar">
              <div class="ai-bar-top">
                <span class="ai-bar-label">
                  ИИ-генератор живого ответа (учитывает пост и всю дискуссию выше):
                </span>
                <div class="tone-pills">
                  <button
                    v-for="t in toneOptions"
                    :key="t.value"
                    type="button"
                    class="tone-pill"
                    :class="{ active: draftTone === t.value }"
                    @click="draftTone = t.value"
                  >
                    {{ t.label }}
                  </button>
                </div>
              </div>

              <div class="ai-bar-controls">
                <input
                  v-model="customHint"
                  type="text"
                  class="input hint-input"
                  placeholder="Подсказка для ИИ (необязательно): например, согласись и уточни деталь…"
                  :disabled="generatingDraft"
                  @keydown.enter.prevent="generateAiDraft"
                />
                <button
                  type="button"
                  class="btn-secondary btn-sm shrink-0"
                  :disabled="generatingDraft"
                  @click="generateAiDraft"
                >
                  {{
                    generatingDraft
                      ? `Генерирую (${draftSeconds} сек)…`
                      : replyDraft
                        ? 'Перегенерировать ИИ'
                        : 'Сгенерировать ответ ИИ'
                  }}
                </button>
              </div>
            </div>

            <label class="field-block">
              <div class="reply-label-row">
                <span class="field-label">
                  {{
                    activeComment.reply_text
                      ? 'Дополнительный ответ в ветку'
                      : 'Текст ответа в MAX'
                  }}
                </span>
                <span class="char-counter">{{ replyDraft.length }} / 3950 симв.</span>
              </div>
              <textarea
                v-model="replyDraft"
                rows="5"
                maxlength="3950"
                class="input reply-textarea"
                placeholder="Напишите ответ вручную или нажмите «Сгенерировать ответ ИИ» выше…"
              />
            </label>

            <div class="composer-footer">
              <span class="max-limit-hint">
                API комментариев MAX поддерживает чистый текст без кликабельных ссылок и @упоминаний
              </span>
              <button
                type="button"
                class="btn-primary"
                :disabled="sendingReply || !replyDraft.trim()"
                @click="sendManualReply"
              >
                {{ sendingReply ? 'Отправка в MAX…' : 'Отправить ответ в MAX' }}
              </button>
            </div>
          </div>
        </template>
      </section>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import PageHeader from '../components/layout/PageHeader.vue'
import { channelsApi, maxCommentsApi } from '../api/index.js'

const channels = ref([])
const selectedChannelId = ref(null)
const statusFilter = ref('new')

const settings = ref({
  auto_reply_enabled: false,
  auto_reply_tone: 'editorial',
  webhook_subscribed: false,
  bot_name: null,
})
const summary = ref({
  unread_count: 0,
  replied_count: 0,
  total_count: 0,
  auto_reply_enabled: false,
})

const comments = ref([])
const activeComment = ref(null)

const draftTone = ref('editorial')
const customHint = ref('')
const replyDraft = ref('')

const loading = ref(false)
const syncing = ref(false)
const savingSettings = ref(false)
const generatingDraft = ref(false)
const draftSeconds = ref(0)
const sendingReply = ref(false)
const moderating = ref(false)

const error = ref('')
const toast = ref('')

let draftClockId = null
let unmounted = false

const maxChannels = computed(() =>
  channels.value.filter((ch) => String(ch.platform || '').toLowerCase() === 'max'),
)

const statusTabs = computed(() => [
  { value: 'new', label: 'Ждут ответа', count: summary.value.unread_count },
  { value: 'replied', label: 'Отвеченные', count: summary.value.replied_count },
  { value: 'all', label: 'Все', count: summary.value.total_count },
  { value: 'ignored', label: 'Пропущенные', count: null },
])

const toneOptions = [
  { value: 'editorial', label: 'Живой диалог' },
  { value: 'witty', label: 'С шуткой / иронией' },
  { value: 'friendly', label: 'Поддержать беседу' },
  { value: 'factual', label: 'Спокойно по делу' },
]

function showToast(msg) {
  toast.value = msg
  setTimeout(() => {
    if (toast.value === msg) toast.value = ''
  }, 3200)
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function avatarInitial(name) {
  const s = String(name || 'П').trim()
  return s ? s[0].toUpperCase() : 'П'
}

function badgeLabel(item) {
  if (item.status === 'replied') {
    return item.reply_mode === 'auto' ? 'Отвечено ИИ (авто)' : 'Отвечено'
  }
  if (item.status === 'ignored') return 'Пропущено'
  return 'Ждёт ответа'
}

function badgeClass(item) {
  if (item.status === 'replied') {
    return item.reply_mode === 'auto' ? 'badge-auto' : 'badge-replied'
  }
  if (item.status === 'ignored') return 'badge-ignored'
  return 'badge-new'
}

function formatDate(iso) {
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleString('ru-RU', {
      day: '2-digit',
      month: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}

function selectComment(item) {
  activeComment.value = item
  replyDraft.value = item.status === 'replied' ? '' : item.ai_draft || ''
  if (item.ai_draft_tone) {
    draftTone.value = item.ai_draft_tone
  }
}

function replaceCommentInList(updated) {
  const idx = comments.value.findIndex((c) => c.id === updated.id)
  if (idx >= 0) {
    if (statusFilter.value === 'new' && updated.status !== 'new') {
      comments.value.splice(idx, 1)
    } else {
      comments.value[idx] = updated
    }
  }
  if (activeComment.value?.id === updated.id) {
    activeComment.value = updated
  }
}

async function loadChannels() {
  try {
    const { data } = await channelsApi.list()
    channels.value = data || []
  } catch {
    channels.value = []
  }
}

async function loadSettingsAndSummary() {
  try {
    const [settingsRes, summaryRes] = await Promise.all([
      maxCommentsApi.getSettings(),
      maxCommentsApi.summary(),
    ])
    settings.value = settingsRes.data
    summary.value = summaryRes.data
  } catch (e) {
    error.value = e?.response?.data?.detail || 'Не удалось загрузить настройки комментариев MAX'
  }
}

async function loadComments() {
  loading.value = true
  error.value = ''
  try {
    const params = { status: statusFilter.value, limit: 120 }
    if (selectedChannelId.value) params.channel_id = selectedChannelId.value
    const [listRes, summaryRes] = await Promise.all([
      maxCommentsApi.list(params),
      maxCommentsApi.summary(),
    ])
    comments.value = listRes.data || []
    summary.value = summaryRes.data
    if (comments.value.length > 0) {
      const preserved =
        activeComment.value &&
        comments.value.find((c) => c.id === activeComment.value.id)
      selectComment(preserved || comments.value[0])
    } else if (statusFilter.value === 'new' && summary.value.total_count > 0) {
      // Если неотвеченных 0, но комментарии есть — оставим пустое окно в фильтре «Ждут ответа»
      activeComment.value = null
    } else {
      activeComment.value = null
    }
  } catch (e) {
    error.value = e?.response?.data?.detail || 'Не удалось загрузить список комментариев'
  } finally {
    loading.value = false
  }
}

function changeStatusFilter(nextStatus) {
  statusFilter.value = nextStatus
  loadComments()
}

async function setAutoReplyMode(enabled) {
  if (settings.value.auto_reply_enabled === enabled) return
  settings.value.auto_reply_enabled = enabled
  await saveSettings()
}

async function saveSettings() {
  savingSettings.value = true
  error.value = ''
  try {
    const { data } = await maxCommentsApi.updateSettings({
      auto_reply_enabled: settings.value.auto_reply_enabled,
      auto_reply_tone: settings.value.auto_reply_tone,
    })
    settings.value = data
    summary.value.auto_reply_enabled = data.auto_reply_enabled
    showToast(
      data.auto_reply_enabled
        ? 'Автоответ ИИ на новые комментарии ВКЛЮЧЁН'
        : 'Переключено в РУЧНОЙ режим ответов',
    )
  } catch (e) {
    error.value = e?.response?.data?.detail || 'Не удалось сохранить настройки режима'
  } finally {
    savingSettings.value = false
  }
}

async function syncWithMax(silent = false) {
  syncing.value = true
  if (!silent) error.value = ''
  try {
    const params = { post_limit: 30 }
    if (selectedChannelId.value) params.channel_id = selectedChannelId.value
    const { data } = await maxCommentsApi.sync(params)
    settings.value.webhook_subscribed = data.webhook_subscribed
    await loadComments()
    if (statusFilter.value === 'new' && comments.value.length === 0 && summary.value.total_count > 0) {
      statusFilter.value = 'all'
      await loadComments()
    }
    if (!silent) {
      showToast(
        `Проверено постов: ${data.scanned_posts}, синхронизировано комментариев: ${data.imported_or_updated}`,
      )
    }
  } catch (e) {
    if (!silent) {
      error.value = e?.response?.data?.detail || 'Ошибка синхронизации с MAX'
    }
  } finally {
    syncing.value = false
  }
}

async function generateAiDraft() {
  if (!activeComment.value) return
  const targetId = activeComment.value.id
  generatingDraft.value = true
  draftSeconds.value = 0
  error.value = ''
  if (draftClockId) clearInterval(draftClockId)
  draftClockId = setInterval(() => {
    draftSeconds.value += 1
  }, 1000)

  try {
    await maxCommentsApi.startAiDraft(targetId, {
      tone: draftTone.value,
      custom_hint: customHint.value.trim() || null,
    })
    const deadline = Date.now() + 240_000
    while (!unmounted && Date.now() < deadline) {
      await sleep(1600)
      if (unmounted) return
      const { data: state } = await maxCommentsApi.getAiDraftStatus(targetId)
      if (state.status === 'completed' && state.comment) {
        replaceCommentInList(state.comment)
        if (activeComment.value?.id === targetId) {
          replyDraft.value = state.draft || state.comment.ai_draft || ''
        }
        showToast('Черновик ответа ИИ готов — можно поправить и отправить')
        return
      }
      if (state.status === 'failed') {
        throw new Error(state.detail || 'Ошибка генерации ответа ИИ')
      }
    }
    throw new Error('Превышено время ожидания ответа ИИ')
  } catch (e) {
    error.value = e?.response?.data?.detail || e?.message || 'Ошибка генерации ответа ИИ'
  } finally {
    if (draftClockId) {
      clearInterval(draftClockId)
      draftClockId = null
    }
    generatingDraft.value = false
  }
}

async function sendManualReply() {
  if (!activeComment.value || !replyDraft.value.trim()) return
  sendingReply.value = true
  error.value = ''
  try {
    const { data } = await maxCommentsApi.reply(activeComment.value.id, {
      text: replyDraft.value.trim(),
    })
    replyDraft.value = ''
    customHint.value = ''
    replaceCommentInList(data)
    const { data: sumData } = await maxCommentsApi.summary()
    summary.value = sumData
    showToast('Ответ опубликован в комментариях MAX')
  } catch (e) {
    error.value = e?.response?.data?.detail || 'Не удалось отправить ответ в MAX'
  } finally {
    sendingReply.value = false
  }
}

async function toggleIgnoreActive() {
  if (!activeComment.value) return
  moderating.value = true
  error.value = ''
  try {
    const nextIgnored = activeComment.value.status !== 'ignored'
    const { data } = await maxCommentsApi.setIgnored(activeComment.value.id, nextIgnored)
    replaceCommentInList(data)
    const { data: sumData } = await maxCommentsApi.summary()
    summary.value = sumData
    showToast(nextIgnored ? 'Комментарий перенесён в «Пропущенные»' : 'Возвращён во входящие')
  } catch (e) {
    error.value = e?.response?.data?.detail || 'Ошибка изменения статуса комментария'
  } finally {
    moderating.value = false
  }
}

async function confirmDeleteComment() {
  if (!activeComment.value) return
  const confirmed = window.confirm(
    `Удалить комментарий пользователя «${activeComment.value.sender_name}» прямо из канала MAX? Восстановить его будет нельзя.`,
  )
  if (!confirmed) return

  moderating.value = true
  error.value = ''
  try {
    const removedId = activeComment.value.id
    await maxCommentsApi.remove(removedId)
    comments.value = comments.value.filter((c) => c.id !== removedId)
    activeComment.value = comments.value[0] || null
    const { data: sumData } = await maxCommentsApi.summary()
    summary.value = sumData
    showToast('Комментарий удалён из MAX')
  } catch (e) {
    error.value = e?.response?.data?.detail || 'Не удалось удалить комментарий в MAX'
  } finally {
    moderating.value = false
  }
}

function onRealtimeCommentEvent() {
  if (!sendingReply.value && !generatingDraft.value) {
    loadComments()
  }
}

onMounted(async () => {
  window.addEventListener('max-comment-update', onRealtimeCommentEvent)
  await Promise.all([loadChannels(), loadSettingsAndSummary()])
  await loadComments()
  if (summary.value.total_count === 0) {
    await syncWithMax(true)
  } else if (statusFilter.value === 'new' && comments.value.length === 0) {
    statusFilter.value = 'all'
    await loadComments()
  }
})

onBeforeUnmount(() => {
  unmounted = true
  window.removeEventListener('max-comment-update', onRealtimeCommentEvent)
  if (draftClockId) {
    clearInterval(draftClockId)
    draftClockId = null
  }
})
</script>

<style scoped>
.mode-card {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 20px;
  padding: 16px 18px;
  margin-bottom: 14px;
  flex-wrap: wrap;
}
.mode-left {
  flex: 1;
  min-width: 280px;
}
.mode-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 6px;
}
.mode-heading {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
}
.status-chip {
  font-size: 11.5px;
  font-weight: 600;
  padding: 2px 9px;
  border-radius: 999px;
}
.chip-manual {
  background: rgba(148, 163, 184, 0.16);
  color: var(--text-secondary);
}
.chip-auto {
  background: rgba(16, 185, 129, 0.18);
  color: #6ee7b7;
  border: 1px solid rgba(16, 185, 129, 0.35);
}
.webhook-chip {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
}
.wh-ok {
  background: rgba(59, 130, 246, 0.14);
  color: #93c5fd;
}
.wh-warn {
  background: rgba(245, 158, 11, 0.14);
  color: #fcd34d;
}
.mode-desc {
  font-size: 12.5px;
  line-height: 1.45;
  color: var(--text-secondary);
  margin: 0;
}
.mode-controls {
  display: flex;
  align-items: flex-end;
  gap: 12px;
  flex-wrap: wrap;
}
.mode-segmented {
  display: inline-flex;
  padding: 3px;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid var(--border-subtle, rgba(255, 255, 255, 0.1));
}
.seg-btn {
  padding: 7px 14px;
  border-radius: 7px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-secondary);
  background: transparent;
  border: none;
  cursor: pointer;
  transition: all 0.15s;
}
.seg-btn.active {
  background: rgba(79, 140, 255, 0.22);
  color: #bfdbfe;
}
.seg-btn.seg-auto.active {
  background: rgba(16, 185, 129, 0.24);
  color: #6ee7b7;
}

.toolbar-card {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  padding: 12px 16px;
  margin-bottom: 14px;
}
.filter-tabs {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.filter-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 8px;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-secondary);
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid transparent;
  cursor: pointer;
}
.filter-tab.active {
  color: var(--text-primary);
  background: rgba(79, 140, 255, 0.15);
  border-color: rgba(79, 140, 255, 0.4);
}
.tab-count {
  font-size: 11px;
  padding: 0 6px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.09);
}
.field-inline {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 11.5px;
  color: var(--text-secondary);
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
  grid-template-columns: 360px 1fr;
  gap: 16px;
  align-items: start;
}
@media (max-width: 980px) {
  .studio-grid {
    grid-template-columns: 1fr;
  }
}

.comments-list-panel {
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
.comments-scroll {
  max-height: 72vh;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.comment-card-item {
  text-align: left;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: inherit;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}
.comment-card-item:hover {
  background: rgba(255, 255, 255, 0.04);
}
.comment-card-item.ignored {
  opacity: 0.6;
}
.comment-card-item.active {
  opacity: 1;
  background: rgba(79, 140, 255, 0.12);
  border-color: rgba(79, 140, 255, 0.45);
}
.item-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 5px;
}
.author-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}
.item-badge {
  font-size: 10.5px;
  padding: 1px 7px;
  border-radius: 999px;
  white-space: nowrap;
}
.badge-new {
  background: rgba(245, 158, 11, 0.18);
  color: #fcd34d;
}
.badge-replied {
  background: rgba(59, 130, 246, 0.18);
  color: #93c5fd;
}
.badge-auto {
  background: rgba(16, 185, 129, 0.18);
  color: #6ee7b7;
}
.badge-ignored {
  background: rgba(148, 163, 184, 0.16);
  color: var(--text-secondary);
}
.item-comment-preview {
  font-size: 13px;
  line-height: 1.4;
  color: var(--text-primary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin-bottom: 6px;
}
.item-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
  color: var(--text-secondary);
}
.meta-post {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.meta-date {
  flex-shrink: 0;
}

.detail-panel {
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.empty-state {
  padding: 28px 16px;
  text-align: center;
  font-size: 13px;
  color: var(--text-secondary);
}
.post-context-box {
  padding: 12px 14px;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid var(--border-subtle, rgba(255, 255, 255, 0.08));
}
.post-context-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.post-channel-tag,
.post-id-tag {
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.06);
  color: var(--text-secondary);
  margin-right: 6px;
}
.post-link {
  font-size: 12px;
  color: #93c5fd;
  text-decoration: none;
}
.post-link:hover {
  text-decoration: underline;
}
.post-context-title {
  font-size: 14px;
  font-weight: 600;
  margin: 0 0 4px;
}
.post-context-excerpt {
  font-size: 12.5px;
  line-height: 1.45;
  color: var(--text-secondary);
  margin: 0;
}

.thread-history-box {
  padding: 12px 14px;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.025);
  border: 1px solid var(--border-subtle, rgba(255, 255, 255, 0.08));
}
.thread-history-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 8px;
}
.thread-history-sub {
  font-weight: 400;
  font-size: 11px;
  opacity: 0.8;
}
.thread-history-list {
  max-height: 220px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.thread-msg {
  padding: 7px 10px;
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.035);
  border-left: 2px solid rgba(148, 163, 184, 0.35);
}
.thread-msg-own {
  background: rgba(16, 185, 129, 0.07);
  border-left-color: rgba(16, 185, 129, 0.55);
}
.thread-msg-current {
  background: rgba(79, 140, 255, 0.12);
  border-left-color: rgba(79, 140, 255, 0.85);
}
.thread-msg-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
  margin-bottom: 2px;
}
.thread-msg-author {
  font-weight: 600;
  color: var(--text-primary);
}
.thread-msg-own .thread-msg-author {
  color: #6ee7b7;
}
.thread-msg-time {
  color: var(--text-secondary);
}
.thread-msg-text {
  font-size: 12.5px;
  line-height: 1.4;
  white-space: pre-wrap;
}

.reader-comment-box {
  padding: 14px 16px;
  border-radius: 10px;
  background: rgba(79, 140, 255, 0.06);
  border: 1px solid rgba(79, 140, 255, 0.22);
}
.reader-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.reader-identity {
  display: flex;
  align-items: center;
  gap: 10px;
}
.avatar-circle {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 14px;
  background: rgba(79, 140, 255, 0.22);
  color: #bfdbfe;
}
.reader-name {
  font-size: 14px;
  font-weight: 600;
}
.reader-time {
  font-size: 11.5px;
  color: var(--text-secondary);
}
.moderation-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.btn-danger-ghost {
  padding: 5px 10px;
  border-radius: 7px;
  font-size: 12px;
  background: rgba(239, 68, 68, 0.1);
  color: #fca5a5;
  border: 1px solid rgba(239, 68, 68, 0.28);
  cursor: pointer;
}
.btn-danger-ghost:hover {
  background: rgba(239, 68, 68, 0.2);
}
.parent-quote {
  font-size: 12px;
  color: var(--text-secondary);
  padding: 6px 10px;
  border-left: 2px solid rgba(148, 163, 184, 0.4);
  margin-bottom: 8px;
}
.reader-text {
  font-size: 14.5px;
  line-height: 1.55;
  white-space: pre-wrap;
}
.auto-skip-note {
  margin-top: 10px;
  font-size: 12px;
  color: #fcd34d;
  background: rgba(245, 158, 11, 0.12);
  padding: 6px 10px;
  border-radius: 6px;
}

.sent-reply-box {
  padding: 12px 14px;
  border-radius: 9px;
  background: rgba(16, 185, 129, 0.08);
  border: 1px solid rgba(16, 185, 129, 0.28);
}
.sent-reply-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}
.sent-reply-badge {
  font-size: 11.5px;
  font-weight: 600;
  color: #6ee7b7;
}
.sent-reply-time {
  font-size: 11.5px;
  color: var(--text-secondary);
}
.sent-reply-text {
  font-size: 13.5px;
  line-height: 1.5;
  white-space: pre-wrap;
}

.composer-box {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-top: 4px;
}
.ai-generator-bar {
  padding: 12px 14px;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid var(--border-subtle, rgba(255, 255, 255, 0.09));
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ai-bar-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.ai-bar-label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-secondary);
}
.tone-pills {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.tone-pill {
  font-size: 11.5px;
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.05);
  color: var(--text-secondary);
  border: 1px solid transparent;
  cursor: pointer;
}
.tone-pill.active {
  background: rgba(79, 140, 255, 0.18);
  color: #bfdbfe;
  border-color: rgba(79, 140, 255, 0.45);
}
.ai-bar-controls {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.hint-input {
  flex: 1;
  min-width: 220px;
  font-size: 12.5px;
}
.field-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.reply-label-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.field-label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-secondary);
}
.char-counter {
  font-size: 11.5px;
  color: var(--text-secondary);
}
.reply-textarea {
  width: 100%;
  resize: vertical;
  line-height: 1.5;
  font-size: 14px;
}
.composer-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.max-limit-hint {
  font-size: 11.5px;
  color: var(--text-secondary);
}
</style>
