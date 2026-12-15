<template>
  <div class="max-w-[1600px] mx-auto px-6 py-12 relative min-h-screen pb-20">
    <!-- Header -->
    <div class="mb-10 flex flex-col md:flex-row md:items-end justify-between gap-6">
      <div>
        <h1 class="text-5xl font-black text-white mb-3 tracking-tight">Groups</h1>
        <p class="text-gray-400 text-lg">Student accounts: they sign in on the same login page and submit from the leaderboard</p>
      </div>
      <button @click="fetchUsers()" class="btn-secondary text-sm">Refresh</button>
    </div>

    <!-- First-boot accounts -->
    <div v-if="initial.length" class="glass-card p-6 mb-8 border border-emerald-500/20">
      <div class="flex items-start justify-between gap-4 flex-wrap mb-4">
        <div>
          <h3 class="text-sm font-black text-white uppercase tracking-widest flex items-center gap-2">
            <span class="w-2 h-2 rounded-full bg-emerald-500"></span> Default accounts
          </h3>
          <p class="text-[11px] text-gray-500 mt-1 max-w-2xl">
            Created on first start, two groups per default task. Hand these out to the students.
            A group drops off this list once you reset its password or delete it; Hide removes the list for good.
          </p>
        </div>
        <div class="flex gap-2">
          <button @click="copyCsv(initial.map(c => ({ username: c.group, password: c.password, task: c.task })))"
                  class="px-4 py-2 rounded-xl bg-emerald-500/20 border border-emerald-500/30 text-[10px] font-black text-emerald-300 uppercase tracking-widest hover:text-white">
            {{ copied === 'initial' ? 'Copied' : 'Copy CSV' }}
          </button>
          <button @click="hideInitial"
                  class="px-4 py-2 rounded-xl bg-white/5 border border-white/10 text-[10px] font-black text-gray-400 uppercase tracking-widest hover:text-white">Hide</button>
        </div>
      </div>
      <div class="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        <div v-for="c in initial" :key="c.group" class="rounded-xl bg-surface-900 border border-white/5 p-4">
          <div class="text-white font-bold text-sm">{{ c.group }}</div>
          <div class="text-emerald-300 font-mono text-sm mt-1 select-all">{{ c.password }}</div>
          <div class="text-[10px] text-gray-500 mt-2 uppercase tracking-widest font-black">{{ taskLabel(c.task) }}</div>
        </div>
      </div>
    </div>

    <div class="grid grid-cols-1 xl:grid-cols-3 gap-8">
      <!-- Add groups -->
      <div class="glass-card p-6 h-fit">
        <h3 class="text-sm font-black text-white uppercase tracking-widest mb-1 flex items-center gap-2">
          <span class="w-2 h-2 rounded-full bg-brand-500"></span> Add Groups
        </h3>
        <p class="text-[11px] text-gray-500 mb-5">
          One group per line. <span class="font-mono text-gray-400">name</span> gets a generated password;
          <span class="font-mono text-gray-400">name,password</span> sets it (6+ characters).
        </p>

        <label class="block text-[10px] font-black text-gray-500 uppercase tracking-widest mb-2">Groups</label>
        <textarea v-model="bulk" rows="6" spellcheck="false" placeholder="Group 1&#10;Group 2&#10;Group 3,their-password"
                  class="w-full bg-surface-950 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none mb-4"></textarea>

        <label class="block text-[10px] font-black text-gray-500 uppercase tracking-widest mb-2">Assigned task</label>
        <select v-model="bulkTask"
                class="w-full bg-surface-950 border border-white/10 rounded-lg px-3 py-2 text-sm text-white focus:border-brand-500 outline-none mb-5">
          <option value="">Any task (group chooses)</option>
          <option v-for="t in tasks" :key="t.name" :value="t.name">{{ taskLabel(t.name) }}</option>
        </select>

        <button @click="addGroups" :disabled="adding || !bulkLines.length"
                class="w-full px-5 py-3 rounded-xl bg-brand-500 hover:bg-brand-600 disabled:opacity-50 text-xs font-black text-white uppercase tracking-widest">
          {{ adding ? 'Creating…' : `Create ${bulkLines.length || ''} group${bulkLines.length === 1 ? '' : 's'}` }}
        </button>

        <!-- Credentials just issued -->
        <div v-if="issued.length" class="mt-6 p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/20">
          <div class="flex items-center justify-between mb-3">
            <div class="text-[10px] font-black text-emerald-400 uppercase tracking-widest">Credentials — shown once</div>
            <div class="flex gap-3">
              <button @click="copyCsv(issued)" class="text-[10px] font-black text-emerald-300 uppercase tracking-widest hover:text-white">{{ copied === 'issued' ? 'Copied' : 'Copy CSV' }}</button>
              <button @click="issued = []" class="text-[10px] font-black text-gray-500 uppercase tracking-widest hover:text-white">Clear</button>
            </div>
          </div>
          <table class="w-full text-xs font-mono">
            <tr v-for="c in issued" :key="c.username">
              <td class="py-1 pr-3 text-white">{{ c.username }}</td>
              <td class="py-1 text-emerald-300 select-all">{{ c.password }}</td>
            </tr>
          </table>
          <p class="text-[10px] text-gray-500 mt-3">Passwords are stored hashed; to give a new one later, use Reset.</p>
        </div>
        <div v-if="addErrors.length" class="mt-4 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-xs space-y-1">
          <div v-for="e in addErrors" :key="e">{{ e }}</div>
        </div>
      </div>

      <!-- Group list -->
      <div class="glass-card overflow-hidden xl:col-span-2">
        <div class="px-6 py-4 border-b border-white/5 flex items-center justify-between">
          <h3 class="text-sm font-black text-white uppercase tracking-widest flex items-center gap-2">
            <span class="w-2 h-2 rounded-full bg-brand-500"></span> {{ users.length }} Groups
          </h3>
          <span class="text-[10px] font-black text-gray-500 uppercase tracking-widest">
            Quota: {{ quota ? `${quota} / 24 h` : 'unlimited' }} · <router-link to="/admin/settings" class="text-brand-400 hover:text-brand-300">change</router-link>
          </span>
        </div>
        <table class="w-full">
          <thead class="bg-white/2">
            <tr>
              <th class="px-4 py-3 text-left text-[10px] font-black text-gray-500 uppercase tracking-widest">Group</th>
              <th class="px-4 py-3 text-left text-[10px] font-black text-gray-500 uppercase tracking-widest">Assigned task</th>
              <th class="px-4 py-3 text-center text-[10px] font-black text-gray-500 uppercase tracking-widest">Today</th>
              <th class="px-4 py-3 text-center text-[10px] font-black text-gray-500 uppercase tracking-widest">Total</th>
              <th class="px-4 py-3 text-center text-[10px] font-black text-gray-500 uppercase tracking-widest">Best</th>
              <th class="px-4 py-3 text-left text-[10px] font-black text-gray-500 uppercase tracking-widest">Last submission</th>
              <th class="px-4 py-3 text-right text-[10px] font-black text-gray-500 uppercase tracking-widest">Actions</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-white/[0.03]">
            <tr v-if="!users.length">
              <td colspan="7" class="px-4 py-12 text-center text-gray-600 italic text-sm">
                {{ loading ? 'Loading…' : 'No groups yet. Add them on the left; students then sign in with those names.' }}
              </td>
            </tr>
            <tr v-for="u in users" :key="u.id" class="hover:bg-white/[0.02]">
              <td class="px-4 py-3 text-sm">
                <input v-if="renaming?.id === u.id" v-model="renaming.name" maxlength="40"
                       @keydown.enter="saveRename(u)" @keydown.esc="renaming = null" @blur="saveRename(u)"
                       class="w-36 bg-surface-950 border border-brand-500 rounded-lg px-2 py-1 text-sm text-white outline-none" />
                <button v-else @click="startRename(u)" title="Rename"
                        class="text-white font-bold hover:text-brand-300 inline-flex items-center gap-1.5 group/name">
                  {{ u.username }}
                  <svg class="w-3 h-3 text-gray-600 group-hover/name:text-brand-300" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15.232 5.232l3.536 3.536M9 13l6.232-6.232a2.5 2.5 0 113.536 3.536L12.536 16.536 9 17l.464-3.536z" />
                  </svg>
                </button>
              </td>
              <td class="px-4 py-3">
                <select :value="u.assigned_task || ''" @change="changeTask(u, $event.target.value)"
                        class="bg-surface-950 border border-white/10 rounded-lg px-2 py-1 text-xs text-gray-200 focus:border-brand-500 outline-none">
                  <option value="">Any task</option>
                  <option v-for="t in tasks" :key="t.name" :value="t.name">{{ taskLabel(t.name) }}</option>
                </select>
              </td>
              <td class="px-4 py-3 text-center font-mono text-xs"
                  :class="(u.settings?.daily_quota ?? quota) && u.submissions_today >= (u.settings?.daily_quota ?? quota) ? 'text-red-400' : 'text-gray-300'">
                {{ u.submissions_today }}<span v-if="(u.settings?.daily_quota ?? quota)" class="text-gray-600">/{{ u.settings?.daily_quota ?? quota }}</span>
              </td>
              <td class="px-4 py-3 text-center font-mono text-xs text-gray-300">{{ u.submissions }}</td>
              <td class="px-4 py-3 text-center font-mono text-sm font-black"
                  :class="u.best_score != null ? 'text-white' : 'text-gray-700'">{{ formatRate(u.best_score) }}</td>
              <td class="px-4 py-3 text-xs text-gray-400">{{ u.last_submission ? formatLocal(u.last_submission) : '—' }}</td>
              <td class="px-4 py-3 text-right whitespace-nowrap">
                <router-link :to="{ path: '/admin/runs', query: { q: u.username } }"
                             class="px-2.5 py-1 rounded-lg bg-white/5 border border-white/5 text-[10px] font-black text-gray-400 hover:text-white uppercase tracking-widest mr-1">Runs</router-link>
                <button @click="openSettings(u)"
                        class="px-2.5 py-1 rounded-lg bg-white/5 border border-white/5 text-[10px] font-black text-brand-300 hover:text-white uppercase tracking-widest mr-1">Settings</button>
                <button @click="resetPassword(u)"
                        class="px-2.5 py-1 rounded-lg bg-white/5 border border-white/5 text-[10px] font-black text-amber-300 hover:text-white uppercase tracking-widest mr-1">Reset</button>
                <button @click="removeUser(u)"
                        class="px-2.5 py-1 rounded-lg bg-white/5 border border-white/5 text-[10px] font-black text-red-400 hover:text-white uppercase tracking-widest">Delete</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Per-group settings -->
    <div v-if="editing" class="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4" @click.self="editing = null">
      <div class="glass-card w-full max-w-2xl max-h-[90vh] overflow-y-auto p-6">
        <h3 class="text-sm font-black text-white uppercase tracking-widest">{{ editing.username }} — settings</h3>
        <p class="text-[11px] text-gray-500 mt-1 mb-4">
          Overrides for this group only. Leave a field empty to use the global value (shown as the placeholder).
        </p>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div v-for="f in NUM_FIELDS" :key="f.key" class="rounded-xl border border-white/10 bg-surface-900 p-4">
            <label class="text-[11px] font-bold text-gray-300">{{ f.label }}</label>
            <input v-model="draft[f.key]" type="number" :min="f.min" step="any" :placeholder="globalText(f.key)"
                   class="mt-2 w-full bg-surface-950 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none" />
            <div v-if="f.help" class="text-[10px] text-gray-500 mt-1">{{ f.help }}</div>
          </div>
        </div>
        <div v-for="b in ['public', 'private']" :key="b" class="grid grid-cols-1 md:grid-cols-2 gap-4 mt-4">
          <div v-for="side in ['start', 'end']" :key="side" class="rounded-xl border border-white/10 bg-surface-900 p-4">
            <label class="text-[11px] font-bold text-gray-300 capitalize">{{ b }} {{ side === 'start' ? 'opens' : 'closes' }}</label>
            <input v-model="draft[`${b}_${side}`]" type="datetime-local"
                   class="mt-2 w-full bg-surface-950 border border-white/10 rounded-lg px-3 py-2 text-sm text-white font-mono focus:border-brand-500 outline-none" />
            <div class="text-[10px] text-gray-500 mt-1">Global: {{ globalText(`${b}_${side}`) }}</div>
          </div>
        </div>
        <div v-if="editError" class="mt-3 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-xs">{{ editError }}</div>
        <div class="flex gap-2 mt-5 flex-wrap">
          <button @click="saveSettings" :disabled="savingEdit"
                  class="px-5 py-2.5 rounded-xl bg-brand-500 hover:bg-brand-600 disabled:opacity-50 text-xs font-black text-white uppercase tracking-widest">Save</button>
          <button @click="Object.keys(draft).forEach(k => draft[k] = '')"
                  class="px-4 py-2.5 rounded-xl bg-white/5 border border-white/10 text-xs font-black text-gray-300 uppercase tracking-widest hover:text-white">Use global for all</button>
          <button @click="editing = null"
                  class="px-4 py-2.5 rounded-xl bg-white/5 border border-white/10 text-xs font-black text-gray-300 uppercase tracking-widest hover:text-white">Cancel</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, nextTick } from 'vue'
import {
  listUsers, createUser, updateUser, deleteUser, listTasks, getSettings,
  getInitialCredentials, hideInitialCredentials, errorText,
} from '../api'
import { useUiStore } from '../stores/ui'
import { formatLocal, toDatetimeLocalInput } from '../utils/datetime'
import { formatRate, taskLabel } from '../utils/format'

const ui = useUiStore()

const users = ref([])
const tasks = ref([])
const quota = ref(0)
const loading = ref(true)

const bulk = ref('')
const bulkTask = ref('')
const adding = ref(false)
const issued = ref([])
const addErrors = ref([])
const copied = ref('')
const initial = ref([])     // first-boot groups still on their generated password
const renaming = ref(null)  // { id, name }

const bulkLines = computed(() =>
  bulk.value.split('\n').map(l => l.trim()).filter(Boolean))

async function fetchUsers() {
  try {
    const [u, i] = await Promise.all([listUsers(), getInitialCredentials()])
    users.value = u.data
    initial.value = i.data
  } catch (err) {
    ui.toast(errorText(err, 'Failed to load groups'), 'error')
  } finally {
    loading.value = false
  }
}

async function addGroups() {
  adding.value = true
  addErrors.value = []
  const failed = []
  for (const line of bulkLines.value) {
    const i = line.indexOf(',')
    const username = (i < 0 ? line : line.slice(0, i)).trim()
    const password = i < 0 ? '' : line.slice(i + 1).trim()
    try {
      const { data } = await createUser({ username, password: password || null, assigned_task: bulkTask.value || null })
      issued.value.push({ username: data.username, password: data.password })
    } catch (err) {
      addErrors.value.push(`${username}: ${errorText(err)}`)
      failed.push(line)
    }
  }
  bulk.value = failed.join('\n')  // keep only what still needs fixing
  adding.value = false
  fetchUsers()
}

async function copyCsv(rows) {
  const withTask = rows.some(c => c.task)
  const csv = [withTask ? 'group,password,task' : 'group,password',
    ...rows.map(c => [c.username, c.password, ...(withTask ? [c.task] : [])].join(','))].join('\n')
  try {
    await navigator.clipboard.writeText(csv)
    copied.value = rows === issued.value ? 'issued' : 'initial'
    setTimeout(() => { copied.value = '' }, 1500)
  } catch {
    ui.toast('Clipboard not available; select the passwords instead', 'error')
  }
}

async function hideInitial() {
  const ok = await ui.confirm({
    title: 'Hide the default account passwords?',
    message: 'They are not stored anywhere else. Copy them first if the students do not have them yet; Reset gives a group a new one.',
    danger: true,
    acceptLabel: 'Hide for good',
  })
  if (!ok) return
  try {
    await hideInitialCredentials()
    initial.value = []
  } catch (err) {
    ui.toast(errorText(err), 'error')
  }
}

async function startRename(u) {
  renaming.value = { id: u.id, name: u.username }
  await nextTick()
  document.querySelector('td input[maxlength="40"]')?.focus()
}

async function saveRename(u) {
  const r = renaming.value
  if (!r || r.id !== u.id) return
  renaming.value = null
  const name = r.name.trim()
  if (!name || name === u.username) return
  try {
    await updateUser(u.id, { username: name })
    ui.toast(`${u.username} renamed to ${name}; the group signs in with the new name`)
  } catch (err) {
    ui.toast(errorText(err, 'Rename failed'), 'error')
  }
  fetchUsers()
}

async function changeTask(u, task) {
  try {
    await updateUser(u.id, { assigned_task: task || null })
    u.assigned_task = task || null
    ui.toast(`${u.username} → ${task ? taskLabel(task) : 'any task'}`)
  } catch (err) {
    ui.toast(errorText(err, 'Update failed'), 'error')
    fetchUsers()
  }
}

function newPassword() {
  const alphabet = 'abcdefghijkmnpqrstuvwxyzACDEFGHJKLMNPQRSTUVWXYZ23456789'
  const bytes = crypto.getRandomValues(new Uint8Array(10))
  return Array.from(bytes, b => alphabet[b % alphabet.length]).join('')
}

async function resetPassword(u) {
  const ok = await ui.confirm({
    title: `Reset password for ${u.username}?`,
    message: 'A new password is generated and shown once, in the credentials box. The group is signed out everywhere.',
    acceptLabel: 'Reset',
  })
  if (!ok) return
  const password = newPassword()
  try {
    await updateUser(u.id, { password })
    issued.value = [...issued.value.filter(c => c.username !== u.username), { username: u.username, password }]
    ui.toast(`New password for ${u.username} is in the credentials box`)
  } catch (err) {
    ui.toast(errorText(err, 'Reset failed'), 'error')
  }
}

async function removeUser(u) {
  const ok = await ui.confirm({
    title: `Delete group ${u.username}?`,
    message: 'The group can no longer sign in and leaves the leaderboard.',
    bullets: [`Its ${u.submissions} run(s) stay in Runs, under the name "${u.username}".`],
    danger: true,
    acceptLabel: 'Delete group',
  })
  if (!ok) return
  try {
    await deleteUser(u.id)
    ui.toast(`${u.username} deleted`)
    fetchUsers()
  } catch (err) {
    ui.toast(errorText(err, 'Delete failed'), 'error')
  }
}

// ── Per-group settings ────────────────────────────────────────────
const NUM_FIELDS = [
  { key: 'daily_quota', label: 'Public submissions per 24 h', min: 0, help: '0 = unlimited' },
  { key: 'private_quota', label: 'Private submissions per task', min: 0, help: '0 = unlimited' },
  { key: 'eval_rounds', label: 'Eval rounds (episodes)', min: 1 },
  { key: 'episode_length_s', label: 'Episode length (s)', min: 1 },
]
const DATE_KEYS = ['public_start', 'public_end', 'private_start', 'private_end']
const editing = ref(null)
const draft = reactive({})
const editError = ref('')
const savingEdit = ref(false)
const globals = ref({})

function globalText(key) {
  const v = globals.value[key]
  if (DATE_KEYS.includes(key)) return v ? formatLocal(v) : 'no limit'
  return v === undefined || v === null || v === '' || Number(v) === 0 && key === 'episode_length_s' ? 'default' : String(v)
}

function openSettings(u) {
  editError.value = ''
  for (const f of NUM_FIELDS) draft[f.key] = u.settings?.[f.key] ?? ''
  for (const k of DATE_KEYS) draft[k] = u.settings?.[k] ? toDatetimeLocalInput(u.settings[k]) : ''
  editing.value = u
}

async function saveSettings() {
  savingEdit.value = true
  editError.value = ''
  try {
    const settings = {}
    for (const f of NUM_FIELDS) settings[f.key] = draft[f.key] === '' ? null : Number(draft[f.key])
    for (const k of DATE_KEYS) settings[k] = draft[k] ? new Date(draft[k]).toISOString() : null
    await updateUser(editing.value.id, { settings })
    ui.toast(`${editing.value.username} settings saved`)
    editing.value = null
    fetchUsers()
  } catch (err) {
    editError.value = errorText(err, 'Save failed')
  } finally {
    savingEdit.value = false
  }
}

onMounted(async () => {
  fetchUsers()
  try {
    const [t, s] = await Promise.all([listTasks(), getSettings()])
    tasks.value = t.data
    quota.value = s.data.daily_quota || 0
    globals.value = s.data
  } catch { /* table still works */ }
})
</script>
