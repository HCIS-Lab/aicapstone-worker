<template>
  <div class="max-w-[1600px] mx-auto px-6 py-12 relative min-h-screen pb-20">
    <!-- Header -->
    <div class="mb-10 flex flex-col md:flex-row md:items-end justify-between gap-6">
      <div>
        <h1 class="text-5xl font-black text-white mb-3 tracking-tight">Settings</h1>
        <p class="text-gray-400 text-lg">Evaluation parameters for every run on this worker</p>
      </div>
    </div>

    <div class="space-y-8">
      <!-- Eval settings -->
      <div class="glass-card p-6">
        <div class="flex justify-between items-center mb-4 flex-wrap gap-3">
          <div>
            <h3 class="text-sm font-black text-white uppercase tracking-widest flex items-center gap-2">
              <span class="w-2 h-2 rounded-full bg-brand-500"></span> Eval Settings
            </h3>
            <p class="text-[11px] text-gray-500 mt-1">
              Apply to the next run that starts (no restart). A task can override episodes and episode
              length, and a single run can override them again. Set
              <span class="font-mono text-gray-300">Total eval timeout</span> to
              <span class="font-mono text-gray-300">0</span> to remove the total-execution-time limit.
            </p>
          </div>
          <button @click="fetchSettings" class="text-[10px] font-black text-gray-400 uppercase tracking-widest hover:text-white">Refresh</button>
        </div>

        <div v-if="!form" class="text-sm text-gray-500 italic py-4">Loading…</div>
        <div v-else class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div v-for="s in FIELDS" :key="s.key" class="rounded-xl border border-white/10 bg-surface-900 p-4">
            <div class="flex items-center justify-between gap-2 mb-2">
              <label class="text-[11px] font-bold text-gray-300">{{ s.label }}</label>
              <span v-if="isChanged(s.key)" class="text-[9px] font-black text-sky-400 uppercase tracking-widest">unsaved</span>
              <span v-else-if="isOverridden(s.key)" class="text-[9px] font-black text-amber-400 uppercase tracking-widest">overridden</span>
              <span v-else class="text-[9px] font-black text-gray-600 uppercase tracking-widest">default</span>
            </div>
            <div class="flex items-center gap-2">
              <button v-if="s.type === 'bool'" @click="form[s.key] = !form[s.key]"
                      :class="form[s.key] ? 'bg-emerald-500 border-emerald-400' : 'bg-white/5 border-white/10'"
                      class="w-14 h-8 rounded-full border flex items-center px-1 transition-colors">
                <span class="w-6 h-6 rounded-full bg-white shadow-md transition-transform duration-200"
                      :class="form[s.key] ? 'translate-x-6' : 'translate-x-0'"></span>
              </button>
              <input v-else v-model="form[s.key]" :type="s.type === 'text' ? 'text' : 'number'"
                     :min="s.min" :step="s.step" :placeholder="s.placeholder"
                     class="flex-1 bg-surface-950 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none" />
              <span class="text-[10px] text-gray-500 font-mono">key: {{ s.key }}</span>
            </div>
            <div class="text-[10px] text-gray-600 mt-1.5">{{ s.help }}</div>
            <div class="text-[10px] text-gray-600 mt-1 font-mono">
              default: {{ display(s.key, defaults?.[s.key]) }} · effective: {{ display(s.key, saved?.[s.key]) }}
            </div>
          </div>
        </div>

        <div v-if="saveError" class="mt-4 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-xs">{{ saveError }}</div>

        <div class="flex gap-2 mt-4 flex-wrap">
          <button @click="save" :disabled="saving || !form"
                  class="px-5 py-2.5 rounded-xl bg-brand-500 hover:bg-brand-600 disabled:opacity-50 text-xs font-black text-white uppercase tracking-widest">
            {{ saving ? 'Saving…' : 'Save Eval Settings' }}
          </button>
          <button @click="form.timeout_sec = 0" :disabled="saving || !form"
                  class="px-4 py-2.5 rounded-xl bg-white/5 border border-white/10 text-xs font-black text-gray-300 uppercase tracking-widest hover:text-white disabled:opacity-50">
            Set timeout = unlimited
          </button>
          <button @click="restoreDefaults" :disabled="saving || !form || !defaults"
                  class="px-4 py-2.5 rounded-xl bg-white/5 border border-white/10 text-xs font-black text-gray-300 uppercase tracking-widest hover:text-white disabled:opacity-50">
            Restore defaults
          </button>
        </div>
      </div>

      <!-- Submission periods: one per leaderboard -->
      <div v-for="b in PERIOD_BOARDS" :key="b.value" class="glass-card p-6">
        <h3 class="text-sm font-black text-white uppercase tracking-widest flex items-center gap-2">
          <span :class="['w-2 h-2 rounded-full', b.value === 'private' ? 'bg-amber-400' : 'bg-brand-500']"></span>
          {{ b.label }} leaderboard period
        </h3>
        <p class="text-[11px] text-gray-500 mt-1 mb-4">
          Students can upload to the {{ b.value }} board only between these two times (your browser's time zone).
          Leave a field empty for no limit. Admin uploads are never blocked.
          <template v-if="b.value === 'public'"> Public submissions are evaluated in real time.</template>
          <template v-else> Private submissions are queued and only evaluated <b class="text-gray-300">after the closing time</b> (with no closing time set, they run immediately).</template>
        </p>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div class="rounded-xl border border-white/10 bg-surface-900 p-4">
            <label class="text-[11px] font-bold text-gray-300">Opens</label>
            <input v-model="period[b.value].start" type="datetime-local"
                   class="mt-2 w-full bg-surface-950 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none" />
          </div>
          <div class="rounded-xl border border-white/10 bg-surface-900 p-4">
            <label class="text-[11px] font-bold text-gray-300">Closes</label>
            <input v-model="period[b.value].end" type="datetime-local"
                   class="mt-2 w-full bg-surface-950 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none" />
          </div>
        </div>
        <div class="mt-3 text-xs" :class="{ open: 'text-emerald-400', before: 'text-amber-300', after: 'text-red-300' }[periodState(b.value)]">
          Right now: {{ { open: 'open for submissions', before: 'not open yet', after: 'closed' }[periodState(b.value)] }}
          <span class="text-gray-500">(saved period)</span>
        </div>
        <div v-if="periodError[b.value]" class="mt-3 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-xs">{{ periodError[b.value] }}</div>
        <div class="flex gap-2 mt-4 flex-wrap">
          <button @click="savePeriod(b.value)" :disabled="!form"
                  class="px-5 py-2.5 rounded-xl bg-brand-500 hover:bg-brand-600 disabled:opacity-50 text-xs font-black text-white uppercase tracking-widest">
            Save {{ b.value }} period
          </button>
          <button @click="period[b.value].start = ''; period[b.value].end = ''; savePeriod(b.value)" :disabled="!form"
                  class="px-4 py-2.5 rounded-xl bg-white/5 border border-white/10 text-xs font-black text-gray-300 uppercase tracking-widest hover:text-white disabled:opacity-50">
            No limit
          </button>
        </div>
      </div>

      <!-- Worker info -->
      <div v-if="auth.me" class="glass-card p-6">
        <h3 class="text-sm font-black text-white uppercase tracking-widest mb-4 flex items-center gap-2">
          <span class="w-2 h-2 rounded-full bg-brand-500"></span> Worker
        </h3>
        <div class="grid grid-cols-2 md:grid-cols-4 gap-6 text-sm">
          <div>
            <div class="text-[10px] font-black text-gray-500 uppercase tracking-widest mb-1">Name</div>
            <div class="text-white font-bold">{{ auth.me.worker_name }}</div>
          </div>
          <div>
            <div class="text-[10px] font-black text-gray-500 uppercase tracking-widest mb-1">GPU</div>
            <div class="text-white font-bold font-mono">{{ auth.me.gpu_id }}</div>
          </div>
          <div>
            <div class="text-[10px] font-black text-gray-500 uppercase tracking-widest mb-1">Mode</div>
            <div class="font-bold uppercase" :class="auth.me.eval_mode === 'real' ? 'text-emerald-400' : 'text-amber-400'">
              {{ auth.me.eval_mode }}
            </div>
          </div>
          <div>
            <div class="text-[10px] font-black text-gray-500 uppercase tracking-widest mb-1">Changed in</div>
            <div class="text-gray-300 font-mono text-xs">.env → <span class="text-gray-500">docker compose up -d</span></div>
          </div>
        </div>
        <p v-if="auth.me.eval_mode === 'mock'" class="mt-4 text-xs text-amber-300/80">
          Mock mode: runs return synthetic scores without Isaac Sim. Use it to try the UI, never for grading.
        </p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { getSettings, getDefaultSettings, updateSettings, errorText } from '../api'
import { useAuthStore } from '../stores/auth'
import { useUiStore } from '../stores/ui'
import { parseUTC, toDatetimeLocalInput } from '../utils/datetime'
import { formatDuration } from '../utils/format'

const FIELDS = [
  { key: 'eval_rounds', label: 'Episodes per eval', type: 'int', min: 1, step: 1,
    help: 'How many episodes one run evaluates; the success rate is over these.' },
  { key: 'episode_length_s', label: 'Episode length (seconds)', type: 'float', min: 0, step: 'any',
    help: 'Simulated time before an episode counts as failed. 0 = each task\'s graded length (cup 20 s, cutlery 40 s, blocks 60 s), as in the course project.' },
  { key: 'timeout_sec', label: 'Total eval timeout (seconds)', type: 'int', min: 0, step: 1,
    help: 'Wall-clock limit for a whole run, Isaac Sim start-up included. 0 = unlimited.' },
  { key: 'device', label: 'Policy device', type: 'text', placeholder: 'cuda:0',
    help: 'cpu, cuda or cuda:N inside the container (the container only sees its own GPU, as cuda:0).' },
  { key: 'action_horizon', label: 'Action horizon override', type: 'int', min: 1, step: 1, placeholder: 'from checkpoint',
    help: 'Actions executed per policy query. Empty = the checkpoint / policy default.' },
  { key: 'daily_quota', label: 'Submissions per group per 24 h', type: 'int', min: 0, step: 1,
    help: 'How many models each student group may submit in any 24-hour window. 0 = unlimited. Admin uploads are not counted.' },
  { key: 'private_quota', label: 'Private submissions per group per task', type: 'int', min: 1, step: 1,
    help: 'How many models each group may submit to the private leaderboard, per task (default 1). A group can be given a different number on the Groups page.' },
  { key: 'record_video', label: 'Record eval video', type: 'bool',
    help: 'Save an mp4 of the run for replay. Costs some GPU time and disk.' },
]

const auth = useAuthStore()
const ui = useUiStore()

const saved = ref(null)
const defaults = ref(null)
const form = ref(null)
const saving = ref(false)
const saveError = ref('')

// Submission periods (public / private): datetime-local strings in the browser's time zone; the API takes ISO.
const PERIOD_BOARDS = [{ value: 'public', label: 'Public' }, { value: 'private', label: 'Private' }]
const period = reactive({ public: { start: '', end: '' }, private: { start: '', end: '' } })
const periodError = reactive({ public: '', private: '' })
const periodState = (board) => {
  const a = parseUTC(saved.value?.[`${board}_start`]), b = parseUTC(saved.value?.[`${board}_end`])
  const now = Date.now()
  return a && now < a ? 'before' : b && now > b ? 'after' : 'open'
}
const toIso = (v) => (v ? new Date(v).toISOString() : null)

async function savePeriod(board) {
  periodError[board] = ''
  try {
    saved.value = (await updateSettings({
      [`${board}_start`]: toIso(period[board].start), [`${board}_end`]: toIso(period[board].end),
    })).data
    form.value[`${board}_start`] = saved.value[`${board}_start`]
    form.value[`${board}_end`] = saved.value[`${board}_end`]
    ui.toast(`${board === 'private' ? 'Private' : 'Public'} submission period saved`)
  } catch (err) {
    periodError[board] = errorText(err, 'Save failed')
  }
}

function display(key, v) {
  if (v === undefined) return '…'
  if (v === null || v === '') return 'auto'
  if (typeof v === 'boolean') return v ? 'on' : 'off'
  if (key === 'daily_quota' && Number(v) === 0) return 'unlimited'
  if (key === 'timeout_sec') return Number(v) === 0 ? 'unlimited' : `${v}s (${formatDuration(Number(v))})`
  return String(v)
}

const norm = (v) => (v === null || v === undefined ? '' : String(v))
const isChanged = (key) => !!saved.value && norm(form.value?.[key]) !== norm(saved.value[key])
const isOverridden = (key) => !!defaults.value && norm(saved.value?.[key]) !== norm(defaults.value[key])

async function fetchSettings() {
  try {
    const [s, d] = await Promise.all([getSettings(), getDefaultSettings()])
    saved.value = s.data
    defaults.value = d.data
    form.value = { ...s.data }
    for (const b of ['public', 'private']) {
      period[b].start = toDatetimeLocalInput(s.data[`${b}_start`])
      period[b].end = toDatetimeLocalInput(s.data[`${b}_end`])
    }
    saveError.value = ''
  } catch (err) {
    ui.toast(errorText(err, 'Failed to load settings'), 'error')
  }
}

function restoreDefaults() {
  form.value = { ...defaults.value }
}

async function save() {
  saving.value = true
  saveError.value = ''
  try {
    // The submission periods have their own cards and Save buttons.
    const { public_start, public_end, private_start, private_end, ...evalOnly } = form.value
    saved.value = (await updateSettings(evalOnly)).data
    form.value = { ...saved.value }
    ui.toast('Settings saved — they apply to runs that start from now on')
  } catch (err) {
    saveError.value = errorText(err, 'Save failed')
  } finally {
    saving.value = false
  }
}

onMounted(fetchSettings)
</script>
