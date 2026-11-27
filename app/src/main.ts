import { createApp } from 'vue'
import App from './App.vue'
import './style.css'
import './mobile.css'
import './folder.css'
import './chat-media.css'
import './account-chat.css'
import './report-review.css'
import './member-switcher.css'
import './family-comparison.css'
import './health-memories.css'
import './health-hub.css'
import './chat-layout.css'
import './health-overview.css'
// Android consumes system and IME insets outside the WebView; browsers use CSS insets.
document.documentElement.dataset.native = /JiaheAndroid\//.test(navigator.userAgent) ? 'android' : ''
function updateViewport() {
  const height = window.visualViewport?.height || window.innerHeight
  if (height > 0) document.documentElement.style.setProperty('--app-height', `${height}px`)
}
window.visualViewport?.addEventListener('resize', updateViewport)
window.addEventListener('resize', updateViewport)
updateViewport()
createApp(App).mount('#app')
