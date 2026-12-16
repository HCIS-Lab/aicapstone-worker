<template>
  <div class="max-w-[1600px] mx-auto px-6 py-12 relative min-h-screen pb-20">
    <!-- Header -->
    <div class="mb-10 flex flex-col md:flex-row md:items-end justify-between gap-6">
      <div>
        <h1 class="text-5xl font-black text-white mb-3 tracking-tight">Tasks &amp; scoring scripts</h1>
        <p class="text-gray-400 text-lg">Each task has a <b class="text-white">public</b> scoring script, and optionally a <b class="text-white">private</b> one for the private leaderboard</p>
      </div>
      <div class="flex items-center gap-4">
        <button @click="fetchTasks"
                class="px-5 py-3 rounded-2xl bg-white/5 border border-white/10 text-xs font-black text-gray-300 hover:text-white hover:bg-white/10 uppercase tracking-widest transition-all">
          Reload
        </button>
        <button @click="openEditor(null)" class="btn-primary text-sm">+ New task</button>
      </div>
    </div>

    <div class="space-y-6">
      <!-- Private script editor -->
      <div v-if="priv" ref="privEl" class="glass-card p-6">
        <h3 class="text-sm font-black text-white uppercase tracking-widest flex items-center gap-2">
          <span class="w-2 h-2 rounded-full bg-amber-400"></span>
          Private leaderboard script · {{ priv.name }}
        </h3>
        <p class="text-xs text-gray-500 mt-2 mb-4 max-w-2xl">
          Used to score submissions that students send to the <b class="text-gray-300">private</b> leaderboard (each group can
          submit there a limited number of times, set in Settings). Usually the same task with different object positions, lighting or seed than the public one.
          Saving here does not change the public script.
        </p>
        <div class="rounded-2xl border border-white/10 bg-surface-900 p-5 space-y-4">
          <div class="flex items-center justify-between gap-3 flex-wrap">
            <div class="flex gap-1 p-1 rounded-lg bg-white/5 border border-white/10">
              <button v-for="k in KINDS" :key="k.value" @click="priv.kind = k.value"
                      :class="['px-3 py-1.5 rounded-md text-[10px] font-black uppercase tracking-widest transition-all',
                               priv.kind === k.value ? 'bg-brand-500 text-white' : 'text-gray-500 hover:text-white']">
                {{ k.label }}
              </button>
            </div>
            <div v-if="priv.kind === 'config'" class="flex gap-2 flex-wrap">
              <button v-if="privDefault" @click="privFromDefault"
                      class="px-3 py-1.5 rounded-lg bg-white/5 border border-white/10 text-[10px] font-black text-amber-300 uppercase tracking-widest hover:text-white">
                Restore default private script
              </button>
              <button @click="privFromPublic"
                      class="px-3 py-1.5 rounded-lg bg-white/5 border border-white/10 text-[10px] font-black text-amber-300 uppercase tracking-widest hover:text-white">
                Copy from public script
              </button>
              <label class="px-3 py-1.5 rounded-lg bg-white/5 border border-white/10 text-[10px] font-black text-gray-300 uppercase tracking-widest hover:text-white cursor-pointer">
                Load .py file
                <input type="file" accept=".py,text/x-python" class="hidden" @change="loadPrivFile" />
              </label>
            </div>
          </div>
          <input v-if="priv.kind === 'builtin'" v-model="priv.gym_id" type="text" placeholder="registered gym id"
                 class="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none" />
          <textarea v-else v-model="priv.content" spellcheck="false" rows="16"
                    placeholder="# paste the private scoring script here, or copy the public one and edit it"
                    class="w-full bg-surface-950 border border-white/10 rounded-xl px-4 py-3 text-xs text-gray-200 font-mono leading-relaxed focus:border-brand-500 outline-none"></textarea>
          <div v-if="privError" class="p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-xs">{{ privError }}</div>
          <div class="flex gap-2">
            <button @click="savePriv" :disabled="privSaving"
                    class="px-5 py-2.5 rounded-xl bg-brand-500 hover:bg-brand-600 disabled:opacity-50 text-xs font-black text-white uppercase tracking-widest">
              {{ privSaving ? 'Saving…' : 'Save private script' }}
            </button>
            <button @click="priv = null"
                    class="px-4 py-2.5 rounded-xl bg-white/5 border border-white/10 text-xs font-black text-gray-300 uppercase tracking-widest hover:text-white">
              Cancel
            </button>
          </div>
        </div>
      </div>

      <!-- Editor -->
      <div v-if="editor" ref="editorEl" class="glass-card p-6">
        <div class="flex items-start justify-between gap-4 flex-wrap mb-6">
          <div>
            <h3 class="text-sm font-black text-white uppercase tracking-widest flex items-center gap-2">
              <span class="w-2 h-2 rounded-full bg-brand-500"></span>
              {{ editor.isNew ? 'New task' : `Edit task · ${editor.name}` }}
            </h3>
            <p class="text-xs text-gray-500 mt-2 max-w-2xl">
              An eval config is a Python file that registers an IsaacLab task — anything
              <span class="font-mono text-gray-400">rollout.py --task=&lt;file.py&gt;</span> accepts. Easiest is to start
              from a default task (buttons on the right) and change its <span class="font-mono text-gray-400">__post_init__</span>.
              A gym id points at a task that is already registered in the simulator package.
            </p>
          </div>
          <div v-if="defaults.length && editor.kind === 'config'" class="flex items-center gap-2 flex-wrap">
            <span class="text-[10px] font-black text-gray-500 uppercase tracking-widest">
              {{ editorDefault ? 'Repo version:' : 'Start from:' }}
            </span>
            <button v-if="editorDefault" @click="useDefault(editorDefault)"
                    class="px-3 py-1.5 rounded-lg bg-white/5 border border-white/10 text-[10px] font-black text-amber-300 uppercase tracking-widest hover:text-white">
              Restore {{ editorDefault.name }}.py
            </button>
            <template v-else>
              <button v-for="d in defaults" :key="d.name" @click="useDefault(d)"
                      class="px-3 py-1.5 rounded-lg bg-white/5 border border-white/10 text-[10px] font-black text-gray-300 uppercase tracking-widest hover:text-white">
                {{ d.name }}.py
              </button>
            </template>
          </div>
        </div>

        <div class="rounded-2xl border border-white/10 bg-surface-900 p-5 space-y-5">
          <div class="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
            <div>
              <label class="text-[10px] font-black text-gray-500 uppercase tracking-widest">Name</label>
              <input v-model="editor.name" type="text" :readonly="!editor.isNew" maxlength="64"
                     placeholder="e.g. cup_stacking_lowlight"
                     class="mt-1 w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none read-only:opacity-60" />
            </div>
            <div>
              <label class="text-[10px] font-black text-gray-500 uppercase tracking-widest">Type</label>
              <div class="mt-1 flex gap-1 p-1 rounded-lg bg-white/5 border border-white/10">
                <button v-for="k in KINDS" :key="k.value" @click="editor.kind = k.value"
                        :class="[
                          'flex-1 px-3 py-1.5 rounded-md text-[10px] font-black uppercase tracking-widest transition-all',
                          editor.kind === k.value ? 'bg-brand-500 text-white' : 'text-gray-500 hover:text-white'
                        ]">
                  {{ k.label }}
                </button>
              </div>
            </div>
            <div>
              <label class="text-[10px] font-black text-gray-500 uppercase tracking-widest">Episodes</label>
              <input v-model="editor.eval_rounds" type="number" min="1" step="1" :placeholder="`default (${settings?.eval_rounds ?? '…'})`"
                     class="mt-1 w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none" />
            </div>
            <div>
              <label class="text-[10px] font-black text-gray-500 uppercase tracking-widest">Episode length (s)</label>
              <input v-model="editor.episode_length_s" type="number" min="1" step="any" :placeholder="`default (${settings?.episode_length_s ?? '…'})`"
                     class="mt-1 w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none" />
            </div>
          </div>

          <div>
            <label class="text-[10px] font-black text-gray-500 uppercase tracking-widest">Description</label>
            <input v-model="editor.description" type="text" maxlength="300" placeholder="Optional — shown in the task list"
                   class="mt-1 w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-white focus:border-brand-500 outline-none" />
          </div>

          <div v-if="editor.kind === 'builtin'">
            <label class="text-[10px] font-black text-gray-500 uppercase tracking-widest">Gym id</label>
            <input v-model="editor.gym_id" type="text" placeholder="HCIS-CupStacking-SingleArm-v0"
                   class="mt-1 w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none" />
          </div>

          <div v-else>
            <div class="flex items-center justify-between gap-3 mb-1 flex-wrap">
              <label class="text-[10px] font-black text-gray-500 uppercase tracking-widest">Eval config (.py)</label>
              <label class="px-3 py-1.5 rounded-lg bg-white/5 border border-white/10 text-[10px] font-black text-gray-300 uppercase tracking-widest hover:text-white cursor-pointer">
                Load .py file
                <input type="file" accept=".py,text/x-python" class="hidden" @change="loadPyFile" />
              </label>
            </div>
            <textarea v-model="editor.content" spellcheck="false" rows="18"
                      placeholder="# paste the eval config here, or load a .py file"
                      class="w-full bg-surface-950 border border-white/10 rounded-xl px-4 py-3 text-xs text-gray-200 font-mono leading-relaxed focus:border-brand-500 outline-none"></textarea>
            <div class="text-[10px] text-gray-600 font-mono mt-1">
              {{ contentStats.lines }} lines · {{ contentStats.kb }} KB (max 1 MB) · syntax checked on save
            </div>
          </div>

          <div v-if="editorError" class="p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-xs">{{ editorError }}</div>

          <div class="flex gap-2">
            <button @click="saveEditor" :disabled="saving || !editor.name"
                    class="px-5 py-2.5 rounded-xl bg-brand-500 hover:bg-brand-600 disabled:opacity-50 text-xs font-black text-white uppercase tracking-widest">
              {{ saving ? 'Saving…' : 'Save task' }}
            </button>
            <button @click="editor = null"
                    class="px-4 py-2.5 rounded-xl bg-white/5 border border-white/10 text-xs font-black text-gray-300 uppercase tracking-widest hover:text-white">
              Cancel
            </button>
          </div>
        </div>
      </div>

      <!-- Task list -->
      <div class="glass-card p-6">
        <div class="flex items-start justify-between gap-4 flex-wrap mb-6">
          <div>
            <h3 class="text-sm font-black text-white uppercase tracking-widest flex items-center gap-2">
              <span class="w-2 h-2 rounded-full bg-brand-500"></span> Task Configurations
            </h3>
            <p class="text-xs text-gray-500 mt-2 max-w-2xl">
              Each run evaluates one task. A task can override the episode count and length from
              Settings; a single run can override them again when it's queued.
              Deleting a task keeps the results of runs that used it.
            </p>
          </div>
          <span class="text-[10px] font-black text-gray-400 uppercase tracking-widest bg-white/5 px-4 py-2 rounded-xl border border-white/5">
            {{ tasks.length }} tasks
          </span>
        </div>

        <div v-if="loading" class="text-center py-8 text-sm text-gray-500">Loading...</div>
        <div v-else-if="!tasks.length" class="text-center py-12 text-gray-600 italic text-sm">No tasks — add one to start evaluating.</div>
        <div v-else class="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div v-for="t in tasks" :key="t.name" class="rounded-2xl border border-white/10 bg-surface-900 p-5">
            <div class="flex items-center gap-3 mb-3 flex-wrap">
              <span class="text-sm font-black text-white">{{ taskLabel(t.name) }}</span>
              <span class="text-[10px] font-mono text-gray-500">{{ t.name }}</span>
              <span v-if="isDefault(t)" class="px-2 py-0.5 rounded-md text-[10px] font-black uppercase bg-white/5 text-gray-400 ml-auto">default</span>
              <span :class="[
                'px-2 py-0.5 rounded-md text-[10px] font-black uppercase',
                isDefault(t) ? '' : 'ml-auto',
                t.kind === 'builtin' ? 'bg-emerald-500/20 text-emerald-400' : 'bg-brand-500/20 text-brand-400'
              ]">
                {{ t.kind === 'builtin' ? 'built-in' : 'eval config' }}
              </span>
            </div>
            <p v-if="t.description" class="text-xs text-gray-400 mb-3">{{ t.description }}</p>
            <div class="bg-white/5 rounded-lg px-3 py-2 text-xs font-mono text-gray-300 mb-3 truncate">
              {{ t.kind === 'builtin' ? t.gym_id : `${t.name}_eval.py` }}
            </div>
            <div class="flex items-center gap-2 mb-3 text-[10px]">
              <span class="font-black text-gray-500 uppercase tracking-widest">Private leaderboard</span>
              <span :class="['px-1.5 py-0.5 rounded font-black uppercase tracking-wider',
                             t.has_private ? 'bg-amber-500/20 text-amber-300' : 'bg-white/5 text-gray-500']">
                {{ t.has_private ? 'script set' : 'off' }}
              </span>
              <div class="ml-auto flex gap-3">
                <button @click="openPriv(t)" class="text-amber-300 hover:text-amber-200 font-black uppercase tracking-widest">
                  {{ t.has_private ? 'edit' : 'add script' }}
                </button>
                <button v-if="t.has_private" @click="removePriv(t)" class="text-red-400 hover:text-red-300 font-black uppercase tracking-widest">remove</button>
              </div>
            </div>
            <div class="flex items-center gap-2 flex-wrap text-[10px]">
              <span class="px-1.5 py-0.5 rounded font-black uppercase tracking-wider"
                    :class="t.overrides?.eval_rounds != null ? 'bg-amber-500/20 text-amber-300' : 'bg-white/5 text-gray-500'">
                {{ effective(t).eval_rounds }} episodes
              </span>
              <span class="px-1.5 py-0.5 rounded font-black uppercase tracking-wider"
                    :class="t.overrides?.episode_length_s != null ? 'bg-amber-500/20 text-amber-300' : 'bg-white/5 text-gray-500'">
                {{ effective(t).episode_length_s }}s / episode
              </span>
              <span class="text-gray-600" v-if="t.updated_at">· updated {{ formatLocalCompact(t.updated_at) }}</span>
              <div class="ml-auto flex gap-3">
                <button @click="editTask(t)" class="text-brand-400 hover:text-brand-300 font-black uppercase tracking-widest">edit public</button>
                <button @click="removeTask(t)" class="text-red-400 hover:text-red-300 font-black uppercase tracking-widest">delete</button>
              </div>
            </div>
          </div>
        </div>
        <div v-if="missingDefaults.length" class="mt-5 p-4 rounded-xl bg-white/[0.02] border border-dashed border-white/10 flex items-center gap-3 flex-wrap">
          <span class="text-xs text-gray-500">Default tasks not in the list:</span>
          <button v-for="d in missingDefaults" :key="d.name" @click="readdDefault(d)"
                  class="px-3 py-1.5 rounded-lg bg-white/5 border border-white/10 text-[10px] font-black text-brand-300 uppercase tracking-widest hover:text-white">
            + {{ d.name }}
          </button>
        </div>
        <p class="text-[10px] text-gray-600 mt-4">
          <span class="text-amber-300">Amber</span> values are set on the task; grey ones come from Settings.
        </p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, nextTick } from 'vue'
import {
  listTasks, getTask, saveTask, deleteTask, savePrivateScript, deletePrivateScript, getSettings, listDefaultTasks, errorText,
} from '../api'
import { useUiStore } from '../stores/ui'
import { formatLocalCompact } from '../utils/datetime'
import { taskLabel } from '../utils/format'

const KINDS = [
  { value: 'config', label: 'Eval .py' },
  { value: 'builtin', label: 'Gym id' },
]

const ui = useUiStore()

const tasks = ref([])
const defaults = ref([])   // the repo's default_tasks/ files
const settings = ref(null)
const loading = ref(true)

const editor = ref(null)
const editorEl = ref(null)
const editorError = ref('')
const saving = ref(false)

const contentStats = computed(() => {
  const c = editor.value?.content || ''
  return { lines: c.split('\n').length, kb: (new Blob([c]).size / 1024).toFixed(1) }
})

const isDefault = (t) => defaults.value.some(d => d.name === t.name)
const missingDefaults = computed(() =>
  defaults.value.filter(d => !tasks.value.some(t => t.name === d.name)))
const editorDefault = computed(() =>
  editor.value && !editor.value.isNew ? defaults.value.find(d => d.name === editor.value.name) : null)

function useDefault(d) {
  const e = editor.value
  e.kind = 'config'
  e.content = d.content
  if (!e.description) e.description = d.description
  if (e.isNew && !e.name) e.name = d.name.startsWith('my_') ? d.name : `my_${d.name}`
}

async function readdDefault(d) {
  try {
    await saveTask(d.name, { content: d.content, description: d.description, overrides: {} })
    ui.toast(`Task "${d.name}" added from the repo`)
    fetchTasks()
  } catch (err) {
    ui.toast(errorText(err), 'error')
  }
}

function effective(t) {
  return {
    eval_rounds: t.overrides?.eval_rounds ?? settings.value?.eval_rounds ?? '…',
    episode_length_s: t.overrides?.episode_length_s ?? settings.value?.episode_length_s ?? '…',
  }
}

async function fetchTasks() {
  try {
    const [t, s, d] = await Promise.all([listTasks(), getSettings(), listDefaultTasks()])
    tasks.value = t.data
    settings.value = s.data
    defaults.value = d.data
  } catch (err) {
    ui.toast(errorText(err, 'Failed to load tasks'), 'error')
  } finally {
    loading.value = false
  }
}

async function openEditor(task) {
  editorError.value = ''
  editor.value = {
    isNew: !task,
    name: task?.name || '',
    kind: task?.kind || 'config',
    description: task?.description || '',
    gym_id: task?.gym_id || '',
    content: task?.content || '',
    eval_rounds: task?.overrides?.eval_rounds ?? '',
    episode_length_s: task?.overrides?.episode_length_s ?? '',
  }
  await nextTick()
  editorEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

async function editTask(t) {
  try {
    openEditor((await getTask(t.name)).data)
  } catch (err) {
    ui.toast(errorText(err), 'error')
  }
}

async function loadPyFile(e) {
  const f = e.target.files[0]
  e.target.value = ''
  if (!f) return
  editor.value.content = await f.text()
  if (editor.value.isNew && !editor.value.name) {
    editor.value.name = f.name.replace(/(_eval)?\.py$/i, '').replace(/[^A-Za-z0-9_.-]/g, '_')
  }
}

async function saveEditor() {
  const e = editor.value
  editorError.value = ''
  saving.value = true
  const builtin = e.kind === 'builtin'
  try {
    await saveTask(e.name.trim(), {
      gym_id: builtin ? e.gym_id : null,
      content: builtin ? null : e.content,
      description: e.description || null,
      overrides: { eval_rounds: e.eval_rounds, episode_length_s: e.episode_length_s },
    })
    ui.toast(`Task "${e.name}" saved`)
    editor.value = null
    fetchTasks()
  } catch (err) {
    editorError.value = errorText(err, 'Save failed')
  } finally {
    saving.value = false
  }
}

async function removeTask(t) {
  const ok = await ui.confirm({
    title: `Delete task "${t.name}"?`,
    message: 'Runs already evaluated on it keep their results. Queued runs for this task will fail.',
    bullets: [
      'Groups assigned to it can no longer submit until you assign them another task.',
      ...(isDefault(t) ? ['It is a default task: you can add it back from the repo version later.'] : []),
    ],
    danger: true,
    acceptLabel: 'Delete',
  })
  if (!ok) return
  try {
    await deleteTask(t.name)
    ui.toast(`Task "${t.name}" deleted`)
    if (editor.value?.name === t.name) editor.value = null
    fetchTasks()
  } catch (err) {
    ui.toast(errorText(err), 'error')
  }
}

// ── Private leaderboard script ─────────────────────────────────────
const priv = ref(null)
const privEl = ref(null)
const privError = ref('')
const privSaving = ref(false)

async function openPriv(t) {
  privError.value = ''
  try {
    const full = (await getTask(t.name)).data
    priv.value = {
      name: t.name,
      kind: full.private_kind || 'config',
      gym_id: full.private_gym_id || '',
      content: full.private_content || '',
      publicContent: full.content || '',
    }
    await nextTick()
    privEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  } catch (err) {
    ui.toast(errorText(err), 'error')
  }
}

const privDefault = computed(() =>
  priv.value ? defaults.value.find(d => d.name === priv.value.name && d.private_content) : null)

function privFromDefault() {
  priv.value.kind = 'config'
  priv.value.content = privDefault.value.private_content
}

function privFromPublic() {
  if (!priv.value.publicContent) {
    ui.toast('The public script of this task is a gym id; nothing to copy', 'error')
    return
  }
  priv.value.content = priv.value.publicContent
}

async function loadPrivFile(e) {
  const f = e.target.files[0]
  e.target.value = ''
  if (f) priv.value.content = await f.text()
}

async function savePriv() {
  const e = priv.value
  privError.value = ''
  privSaving.value = true
  try {
    await savePrivateScript(e.name, {
      gym_id: e.kind === 'builtin' ? e.gym_id : null,
      content: e.kind === 'builtin' ? null : e.content,
    })
    ui.toast(`Private script of "${e.name}" saved`)
    priv.value = null
    fetchTasks()
  } catch (err) {
    privError.value = errorText(err, 'Save failed')
  } finally {
    privSaving.value = false
  }
}

async function removePriv(t) {
  const ok = await ui.confirm({
    title: `Remove the private leaderboard of "${t.name}"?`,
    message: 'Students can no longer submit to it. Results of private runs already scored are kept.',
    danger: true,
    acceptLabel: 'Remove',
  })
  if (!ok) return
  try {
    await deletePrivateScript(t.name)
    ui.toast('Private script removed')
    fetchTasks()
  } catch (err) {
    ui.toast(errorText(err), 'error')
  }
}

onMounted(fetchTasks)
</script>
