<template>
  <section class="correction-panel" data-testid="correction-panel">
    <header class="panel-head">
      <h3>重编号勘正与入库核验</h3>
      <p class="page-desc">
        凭稳定器物身份认领遗物，消解同号撞号；勘正沿革与搁置申请持久留痕，
        旧卡与出土层位可按改正前记录回查。
      </p>
    </header>

    <p v-if="message" class="feedback" :class="messageOk ? 'feedback-ok' : 'error-text'">
      {{ message }}
    </p>

    <div class="panel-grid">
      <!-- 发起勘正 -->
      <form class="panel-card" data-testid="open-correction" @submit.prevent="submitCorrection">
        <h4>发起重编号勘正</h4>
        <label class="create-field"><span>旧编号（撞号）</span>
          <input v-model="form.old_number" data-testid="corr-old" placeholder="如 Q07" required />
        </label>
        <label class="create-field"><span>认领器物身份</span>
          <input v-model="form.artifact_identity" data-testid="corr-identity"
                 placeholder="如 ART-0004" required />
        </label>
        <label class="create-field"><span>新编号（唯一对应一件）</span>
          <input v-model="form.new_number" data-testid="corr-new" placeholder="如 Q07-M" required />
        </label>
        <label class="create-field"><span>勘正事由</span>
          <input v-model="form.reason" data-testid="corr-reason" placeholder="消解旧编号撞号" />
        </label>
        <button class="btn primary" type="submit" :disabled="busy">
          {{ busy ? '提交中…' : '建立勘正单' }}
        </button>
      </form>

      <!-- 入库核验 -->
      <form class="panel-card" data-testid="intake-verify" @submit.prevent="submitVerify">
        <h4>入库核验（凭据签发）</h4>
        <p class="hint">按编号须唯一解析；撞号或勘正中请改凭器物身份核验独立实体。</p>
        <label class="create-field"><span>器物编号</span>
          <input v-model="verifyForm.artifact_number" data-testid="verify-number"
                 placeholder="新号或已唯一的旧号" />
        </label>
        <label class="create-field"><span>器物身份（优先）</span>
          <input v-model="verifyForm.artifact_identity" data-testid="verify-identity"
                 placeholder="如 ART-0005" />
        </label>
        <label class="create-field"><span>核验人</span>
          <input v-model="verifyForm.operator" data-testid="verify-operator" placeholder="仓管员" />
        </label>
        <button class="btn primary" type="submit" :disabled="busy">发起核验</button>
        <ul v-if="lastCredentials.length" class="cred-list" data-testid="cred-list">
          <li v-for="cred in lastCredentials" :key="cred.凭据号">
            {{ cred.凭据号 }} · {{ cred.器物身份 }} · {{ cred.核验时间 }}
          </li>
        </ul>
      </form>
    </div>

    <!-- 勘正沿革台账 -->
    <div class="panel-card" data-testid="correction-journal">
      <div class="card-head">
        <h4>重编号勘正沿革（持久保留）</h4>
        <button class="btn ghost" type="button" @click="reload">刷新</button>
      </div>
      <table class="data-table">
        <thead>
          <tr>
            <th>勘正单</th><th>状态</th><th>旧编号</th><th>新编号</th>
            <th>器物身份</th><th>改正前层位</th><th>时间</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="corr in corrections" :key="corr.id" :data-status="corr.status">
            <td>{{ corr.id }}</td>
            <td>{{ corr.status }}</td>
            <td>{{ corr.旧编号 }}</td>
            <td>{{ corr.新编号 }}</td>
            <td>{{ corr.器物身份 }}</td>
            <td>{{ corr.改正前记录.出土层位 }}</td>
            <td>{{ corr.完成时间 ?? corr.发起时间 }}</td>
            <td class="row-actions">
              <button v-if="corr.status === '进行中'" class="link" type="button"
                      data-testid="complete-corr" @click="complete(corr.id)">办结</button>
              <button v-if="corr.status === '进行中'" class="link" type="button"
                      data-testid="cancel-corr" @click="cancel(corr.id)">撤销</button>
              <span v-else class="hint">{{ corr.撤销原因 ?? '已留痕' }}</span>
            </td>
          </tr>
          <tr v-if="!corrections.length">
            <td colspan="8" class="empty-state">暂无勘正记录</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 搁置申请台账 -->
    <div class="panel-card" data-testid="holds-journal">
      <h4>搁置申请（勘正未决期间留痕，不覆盖旧依据）</h4>
      <table class="data-table">
        <thead>
          <tr>
            <th>申请号</th><th>类型</th><th>涉及编号</th><th>原因</th>
            <th>状态</th><th>处置说明</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="hold in holds" :key="hold.id" :data-status="hold.status">
            <td>{{ hold.id }}</td>
            <td>{{ hold.kind }}</td>
            <td>{{ hold.request_number }}</td>
            <td>{{ hold.reason }}</td>
            <td>{{ hold.status }}</td>
            <td>{{ hold.resolution ?? '—' }}</td>
            <td>
              <button v-if="hold.status === '搁置中'" class="link" type="button"
                      :data-testid="`retry-${hold.id}`" @click="retry(hold.id)">重试</button>
              <span v-else class="hint">已处置</span>
            </td>
          </tr>
          <tr v-if="!holds.length">
            <td colspan="7" class="empty-state">暂无搁置申请</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  cancelCorrection,
  completeCorrection,
  listCorrections,
  listHolds,
  openCorrection,
  retryHold,
  verifyIntake,
} from '@/api/correction-service'
import type { CorrectionRecord, HoldRecord, IntakeResult } from '@/data/types'

const corrections = ref<CorrectionRecord[]>([])
const holds = ref<HoldRecord[]>([])
const busy = ref(false)
const message = ref('')
const messageOk = ref(true)
const lastCredentials = ref<IntakeResult['credentials']>([])

const form = ref({ old_number: '', artifact_identity: '', new_number: '', reason: '' })
const verifyForm = ref({ artifact_number: '', artifact_identity: '', operator: '' })

function notify(text: string, ok = true) {
  message.value = text
  messageOk.value = ok
}

async function reload() {
  const [corrResult, holdResult] = await Promise.all([listCorrections(), listHolds()])
  if (corrResult.ok) corrections.value = corrResult.body.items
  if (holdResult.ok) holds.value = holdResult.body.items
}

async function submitCorrection() {
  busy.value = true
  try {
    const result = await openCorrection({ ...form.value })
    if (result.ok) {
      notify(result.body.message)
      form.value = { old_number: '', artifact_identity: '', new_number: '', reason: '' }
    } else {
      notify(result.message, false)
    }
    await reload()
  } finally {
    busy.value = false
  }
}

async function complete(id: string) {
  const result = await completeCorrection(id)
  notify(result.ok ? result.body.message : result.message, result.ok)
  await reload()
}

async function cancel(id: string) {
  const result = await cancelCorrection(id)
  notify(result.ok ? result.body.message : result.message, result.ok)
  await reload()
}

async function retry(id: string) {
  const result = await retryHold(id)
  notify(result.ok ? result.body.message : result.message, result.ok)
  await reload()
}

async function submitVerify() {
  busy.value = true
  try {
    const result = await verifyIntake({ ...verifyForm.value })
    if (result.ok) {
      lastCredentials.value = result.body.credentials
      notify(`${result.body.message}：有效凭据 ${result.body.credential_count} 张`)
    } else {
      // 409 多为撞号/勘正搁置：提示改用器物身份，并刷新搁置台账。
      notify(result.message, false)
    }
    await reload()
  } finally {
    busy.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.correction-panel {
  margin: 16px 0;
  border-top: 2px solid var(--border);
  padding-top: 16px;
}
.panel-head h3 {
  margin: 0 0 4px;
}
.panel-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-bottom: 12px;
}
.panel-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px;
  margin-bottom: 12px;
}
.panel-card h4 {
  margin: 0 0 10px;
}
.card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.hint {
  color: var(--muted);
  font-size: 12px;
}
.feedback {
  font-size: 13px;
  padding: 8px 10px;
  border-radius: 6px;
}
.feedback-ok {
  color: #067647;
  background: #ecfdf3;
}
.cred-list {
  margin: 10px 0 0;
  padding-left: 18px;
  font-size: 12px;
  color: var(--muted);
}
</style>
