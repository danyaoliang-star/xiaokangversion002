<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { CircleAlert, Eye, EyeOff, HeartPulse, LoaderCircle, RefreshCw, Settings } from 'lucide-vue-next'

type Challenge = { id: string; image: string }

const props = defineProps<{
  checking: boolean
  submitting: boolean
  error?: { message: string; field?: 'credentials' | 'captcha' }
  canOpenServerSettings: boolean
  requestChallenge: () => Promise<Challenge>
}>()
const emit = defineEmits<{
  submit: [credentials: { username: string; password: string; captcha_id: string; captcha_code: string }]
  edit: []
  serverSettings: []
}>()

const username = ref('')
const password = ref('')
const passwordVisible = ref(false)
const usernameField = ref<HTMLInputElement>()
const captcha = ref<Challenge>()
const captchaCode = ref('')
const captchaLoading = ref(false)
const captchaError = ref('')
const rejectedCredentials = computed(() => props.error?.field === 'credentials')
const rejectedCaptcha = computed(() => props.error?.field === 'captcha')

async function refreshCaptcha() {
  if (captchaLoading.value || props.checking || props.submitting) return
  captchaLoading.value = true
  captcha.value = undefined
  captchaCode.value = ''
  captchaError.value = ''
  try {
    captcha.value = await props.requestChallenge()
  } catch {
    captchaError.value = '验证码加载失败，请点击重试。'
  } finally {
    captchaLoading.value = false
  }
}

watch(() => props.checking, checking => { if (!checking) void refreshCaptcha() }, { immediate: true })
watch(() => props.submitting, (submitting, wasSubmitting) => {
  if (wasSubmitting && !submitting) void refreshCaptcha()
})

function submit() {
  if (props.checking || props.submitting || !captcha.value) return
  const account = username.value.trim()
  if (!account) {
    username.value = ''
    nextTick(() => usernameField.value?.reportValidity())
    return
  }
  passwordVisible.value = false
  emit('submit', { username: account, password: password.value, captcha_id: captcha.value.id, captcha_code: captchaCode.value })
}
</script>

<template>
  <main class="sign-in">
    <div class="sign-in-frame">
      <aside class="sign-in-intro">
        <div class="sign-in-brand">
          <span class="brand-icon"><HeartPulse :size="24" :stroke-width="1.8" aria-hidden="true" /></span>
          <div><strong>家和</strong><span>家庭健康档案</span></div>
        </div>
        <div class="intro-copy">
          <p class="intro-title">和家人一起<br>照顾日常健康</p>
          <p class="intro-description">整理检查报告，记录指标变化。</p>
        </div>
        <div class="intro-art" aria-hidden="true">
          <HeartPulse :size="90" :stroke-width="1.15" />
        </div>
      </aside>

      <section class="sign-in-content" aria-labelledby="login-heading">
        <header class="sign-in-header">
          <h1 id="login-heading">账号登录</h1>
          <p>查看你有权限访问的家庭健康档案。</p>
        </header>

        <form class="sign-in-form" aria-labelledby="login-heading" @submit.prevent="submit">
          <div class="field-group">
            <label for="login-username">账号</label>
            <div class="sign-in-field" :class="{ 'is-invalid': rejectedCredentials }">
              <input id="login-username" ref="usernameField" v-model="username" name="username" required
                autocomplete="username" autocapitalize="none" :spellcheck="false" placeholder="请输入账号"
                :readonly="submitting" :aria-invalid="rejectedCredentials || undefined"
                :aria-describedby="rejectedCredentials ? 'credentials-error' : undefined" @input="emit('edit')">
            </div>
          </div>

          <div class="field-group">
            <label for="login-password">密码</label>
            <div class="sign-in-field" :class="{ 'is-invalid': rejectedCredentials }">
              <input id="login-password" v-model="password" name="password" required
                :type="passwordVisible ? 'text' : 'password'" autocomplete="current-password" placeholder="请输入密码"
                autocapitalize="none" :spellcheck="false" :readonly="submitting"
                :aria-invalid="rejectedCredentials || undefined"
                :aria-describedby="rejectedCredentials ? 'credentials-error' : undefined" @input="emit('edit')">
              <button class="password-toggle" type="button" :aria-label="passwordVisible ? '隐藏密码' : '显示密码'"
                :disabled="submitting" @click="passwordVisible = !passwordVisible">
                <EyeOff v-if="passwordVisible" :size="19" aria-hidden="true" />
                <Eye v-else :size="19" aria-hidden="true" />
              </button>
            </div>
            <p v-if="rejectedCredentials" id="credentials-error" class="field-feedback is-error" role="alert">
              <CircleAlert :size="15" aria-hidden="true" />{{ error?.message }}
            </p>
          </div>

          <div class="field-group">
            <label for="login-captcha">验证码</label>
            <div class="captcha-row">
              <div class="sign-in-field" :class="{ 'is-invalid': rejectedCaptcha }">
                <input id="login-captcha" v-model="captchaCode" name="captcha_code" required minlength="5" maxlength="5"
                  autocomplete="off" autocapitalize="characters" :spellcheck="false" placeholder="输入图中字符"
                  :aria-invalid="rejectedCaptcha || undefined" aria-describedby="captcha-feedback"
                  :readonly="submitting || !captcha" @input="emit('edit')">
              </div>
              <button class="captcha-refresh" type="button" :disabled="checking || submitting || captchaLoading"
                :aria-label="captcha ? '换一张验证码' : '获取验证码'" @click="refreshCaptcha">
                <template v-if="captcha">
                  <img :src="captcha.image" width="150" height="50" alt="图形验证码">
                  <span class="captcha-refresh-icon"><RefreshCw :size="16" aria-hidden="true" /></span>
                </template>
                <LoaderCircle v-else-if="checking || captchaLoading" class="sign-in-spinner" :size="19" aria-hidden="true" />
                <span v-else>重新获取</span>
              </button>
            </div>
            <p v-if="captchaError || rejectedCaptcha" id="captcha-feedback" class="field-feedback is-error" role="alert">
              <CircleAlert :size="15" aria-hidden="true" />{{ captchaError || error?.message }}
            </p>
            <p v-else id="captcha-feedback" class="field-feedback" aria-live="polite">
              {{ checking || captchaLoading ? '正在获取验证码…' : '不区分大小写，点击图片可更换。' }}
            </p>
          </div>

          <p v-if="error && !error.field" class="sign-in-error" role="alert">
            <CircleAlert :size="17" aria-hidden="true" />{{ error.message }}
          </p>
          <div class="sign-in-submit-row">
            <button class="sign-in-submit" type="submit" :disabled="checking || submitting || !captcha">
              <LoaderCircle v-if="checking || submitting" class="sign-in-spinner" :size="19" aria-hidden="true" />
              {{ checking ? '正在检查会话…' : submitting ? '正在登录…' : '登录' }}
            </button>
            <span class="sign-in-announcement" role="status">{{ checking ? '正在检查会话' : submitting ? '正在登录' : '' }}</span>
          </div>
        </form>

        <button v-if="canOpenServerSettings" type="button" class="sign-in-settings" @click="emit('serverSettings')">
          <Settings :size="17" aria-hidden="true" />服务器设置
        </button>
      </section>
    </div>
  </main>
</template>

<style scoped>
.sign-in {
  --login-text: #1c2642;
  --login-muted: #56617c;
  --login-accent: #354bac;
  --login-border: #d8ddec;
  --login-error: #a32c3e;
  margin: 0;
  width: 100%;
  min-height: 100vh;
  min-height: 100dvh;
  display: grid;
  align-items: center;
  padding: max(32px, env(safe-area-inset-top)) max(24px, env(safe-area-inset-right))
    max(32px, env(safe-area-inset-bottom)) max(24px, env(safe-area-inset-left));
  color: var(--login-text);
  background: #f5f6fc;
}

.sign-in-frame {
  display: grid;
  grid-template-columns: minmax(290px, 0.9fr) minmax(360px, 1fr);
  width: min(100%, 930px);
  margin: 0 auto;
  overflow: hidden;
  border: 1px solid #e1e4f0;
  border-radius: 24px;
  background: #fff;
  box-shadow: 0 12px 40px #1826590d;
}

.sign-in-intro {
  display: flex;
  flex-direction: column;
  position: relative;
  isolation: isolate;
  padding: clamp(32px, 4.5vw, 52px);
  overflow: hidden;
  background: linear-gradient(152deg, #eef0ff 20%, #e4e9ff 100%);
}

.sign-in-brand { display: flex; align-items: center; gap: 11px; }
.brand-icon {
  flex: 0 0 44px;
  height: 44px;
  display: grid;
  place-items: center;
  border: 1px solid #ced8fb;
  border-radius: 13px;
  background: #e4eaff;
  color: var(--login-accent);
}
.sign-in-brand strong { display: block; margin-bottom: 3px; font-size: 20px; font-weight: 700; line-height: 1.1; }
.sign-in-brand div > span { display: block; color: var(--login-muted); font-size: 12px; line-height: 1.3; }

.intro-copy { margin-top: clamp(44px, 7vh, 72px); }
.intro-title { margin: 0 0 13px; font-size: clamp(30px, 3.5vw, 42px); line-height: 1.34; font-weight: 700; }
.intro-description { margin: 0; color: var(--login-muted); font-size: 15px; }
.intro-art {
  display: grid;
  place-items: center;
  width: clamp(160px, 21vw, 220px);
  aspect-ratio: 1;
  margin: auto 0 0 auto;
  border: 1px solid #ffffff9c;
  border-radius: 50%;
  background: radial-gradient(circle, #f6f8ff 0 43%, #ffffff80 44% 60%, #ffffff30 61% 100%);
  color: #6374c8;
}

.sign-in-content {
  min-width: 0;
  width: 100%;
  padding: clamp(34px, 5vw, 58px);
  align-self: center;
}
.sign-in-header { margin-bottom: 25px; }
.sign-in-header h1 { margin: 0 0 8px; letter-spacing: 0; font-size: clamp(28px, 3.2vw, 36px); font-weight: 700; line-height: 1.2; }
.sign-in-header p { margin: 0; color: var(--login-muted); font-size: 14px; }

.sign-in-form { display: grid; gap: 16px; }
.field-group { display: grid; min-width: 0; gap: 7px; }
.sign-in-form label { font-size: 14px; font-weight: 600; color: var(--login-text); }
.sign-in-field {
  display: flex;
  align-items: center;
  min-width: 0;
  min-height: 51px;
  border: 1px solid var(--login-border);
  border-radius: 11px;
  background: #fff;
}
.sign-in-field:focus-within { border-color: #6379d0; box-shadow: 0 0 0 2px #dee6fd; }
.sign-in-field.is-invalid { border-color: #c85f6d; }
.sign-in-field.is-invalid:focus-within { box-shadow: 0 0 0 2px #fae1e6; }
.sign-in-field input {
  flex: 1;
  width: 100%;
  padding: 11px 13px;
  border: 0;
  border-radius: inherit;
  outline: 0;
  background: transparent;
  color: var(--login-text);
  font-size: 16px;
}
.sign-in-field input::placeholder { color: #68728a; opacity: 1; }
.password-toggle {
  flex: 0 0 44px;
  min-height: 44px;
  border: 0;
  padding: 0;
  background: transparent;
  color: var(--login-muted);
}
.password-toggle:focus-visible { outline-offset: -3px; }

.captcha-row { display: grid; grid-template-columns: minmax(0, 1fr) clamp(131px, 40%, 170px); gap: 8px; }
.captcha-refresh {
  gap: 0;
  min-width: 0;
  min-height: 51px;
  padding: 0;
  overflow: hidden;
  border: 1px solid #deddf1;
  border-radius: 11px;
  background: #efedfd;
  color: var(--login-accent);
  font-size: 13px;
}
.captcha-refresh img { flex: 1; width: 100%; height: 47px; min-width: 0; object-fit: contain; }
.captcha-refresh-icon {
  flex: 0 0 35px;
  display: grid;
  align-self: stretch;
  place-items: center;
  border-left: 1px solid #deddf1;
  background: #ffffff70;
}
.field-feedback, .sign-in-error {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--login-muted);
}
.field-feedback svg, .sign-in-error svg { flex-shrink: 0; margin-top: 1px; }
.field-feedback.is-error, .sign-in-error { color: var(--login-error); }
.sign-in-error {
  padding: 9px 11px;
  border: 1px solid #f0d4d9;
  border-radius: 9px;
  background: #fff3f5;
  font-size: 13px;
}

.sign-in-submit-row { margin-top: 4px; }
.sign-in-submit {
  width: 100%;
  min-height: 50px;
  border-radius: 11px;
  color: #fff;
  background: var(--login-accent);
  font-size: 16px;
  font-weight: 600;
}
.sign-in-submit:disabled { opacity: 0.7; }
.sign-in-spinner { animation: sign-in-spin 1s linear infinite; }
@keyframes sign-in-spin { to { transform: rotate(360deg); } }
.sign-in-announcement { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
.sign-in-settings {
  display: flex;
  min-height: 44px;
  margin: 12px auto 0;
  padding: 0 10px;
  color: var(--login-muted);
  background: transparent;
  font-size: 13px;
}

@media (max-width: 760px) {
  .sign-in {
    align-items: start;
    padding: max(clamp(29px, 5.5vh, 52px), env(safe-area-inset-top)) max(25px, env(safe-area-inset-right))
      max(24px, env(safe-area-inset-bottom)) max(25px, env(safe-area-inset-left));
    background: #f8f9fd;
  }
  .sign-in-frame {
    grid-template-columns: minmax(0, 1fr);
    width: min(100%, 406px);
    overflow: visible;
    border: 0;
    border-radius: 0;
    background: transparent;
    box-shadow: none;
  }
  .sign-in-intro { padding: 0; overflow: visible; background: transparent; }
  .intro-copy, .intro-art { display: none; }
  .sign-in-content { padding: 0; margin-top: 33px; }
  .sign-in-header { margin-bottom: 22px; }
}

@media (max-width: 355px) {
  .sign-in { padding-inline: max(18px, env(safe-area-inset-left)) max(18px, env(safe-area-inset-right)); }
}

@media (prefers-reduced-motion: reduce) {
  .sign-in-spinner { animation: none; }
}
</style>
