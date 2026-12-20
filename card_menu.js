// 12-20: opens a 일정 card's menu by double-click or right-click (phone: double-tap or long press).
// Streamlit has no such events, so this presses the card's hidden menu button. It is put into the app page
// itself, once, because the frame it arrives in is made anew on every run.
(() => {
  const main = () => {
    if (window.__cardMenu) window.__cardMenu.abort()
    const stop = window.__cardMenu = new AbortController()
    const on = (type, fn) => document.addEventListener(type, fn, {capture: true, signal: stop.signal})
    const cardOf = e => e.target.closest && e.target.closest('[class*="st-key-day_card_"], [class*="st-key-cal_card_"], [class*="st-key-urgent_card_"], .st-key-now_card')
    const busy = e => e.target.closest('input, textarea, select, button, label, a, form, [role="button"], [role="checkbox"]')
    let tap = {card: null, at: 0, x: 0, y: 0}, fold = null, press = null, opened = 0, quiet = 0

    function open(card, x, y) {
      if (Date.now() - opened < 700) return  // a long press is also a contextmenu event on some phones
      opened = Date.now()
      clearTimeout(fold)
      getSelection().removeAllRanges()
      const button = card.querySelector('[class*="st-key-card_dots_"] button, .st-key-now_buttons [data-testid="stPopover"] button')
      if (!button) return
      const left = Math.max(8, Math.min(x, innerWidth - 270)), top = Math.max(8, Math.min(y, innerHeight - 440))
      document.body.style.setProperty('--menu-x', left + 'px')
      document.body.style.setProperty('--menu-y', top + 'px')
      document.body.dataset.cardMenu = '1'
      if (button.getAttribute('aria-expanded') !== 'true') button.click()
    }

    on('contextmenu', e => {
      const card = cardOf(e)
      if (!card || e.target.closest('input, textarea')) return
      e.preventDefault()
      open(card, e.clientX, e.clientY)
    })
    on('click', e => {
      if (!e.isTrusted || !e.detail) return  // our own press below, or the keyboard
      // A menu opened by its own visible button sits under that button, not where the last press was.
      if (e.target.closest('[data-testid="stPopover"] button')) delete document.body.dataset.cardMenu
      const card = cardOf(e)
      if (card && Date.now() < quiet) { e.preventDefault(); e.stopPropagation(); return }  // the finger leaving a long press
      if (!card || busy(e)) { tap.card = null; return }
      const now = Date.now(), again = tap.card === card && now - tap.at < 450 &&
        Math.hypot(e.clientX - tap.x, e.clientY - tap.y) < 30
      const summary = e.target.closest('summary')
      if (summary) { e.preventDefault(); e.stopPropagation() }
      clearTimeout(fold)
      if (again) {
        tap.card = null
        open(card, e.clientX, e.clientY)
        return
      }
      tap = {card, at: now, x: e.clientX, y: e.clientY}
      // One press folds or unfolds the card, after a moment in which a second press may still come.
      if (summary) fold = setTimeout(() => summary.click(), 250)
    })
    on('pointerdown', e => {
      const card = e.pointerType === 'touch' && cardOf(e)
      clearTimeout(press && press.timer)
      press = null
      if (!card || busy(e)) return
      const x = e.clientX, y = e.clientY
      press = {x, y, timer: setTimeout(() => { quiet = Date.now() + 1500; open(card, x, y) }, 500)}
    })
    on('pointermove', e => {
      if (press && Math.hypot(e.clientX - press.x, e.clientY - press.y) > 10) { clearTimeout(press.timer); press = null }
    })
    for (const type of ['pointerup', 'pointercancel']) on(type, () => {
      if (press) { clearTimeout(press.timer); press = null }
      if (quiet > Date.now()) quiet = Date.now() + 80  // only the click that ends the long press
    })
  }
  const page = window.parent.document
  const code = '(' + main + ')()'
  const old = page.getElementById('card-menu-script')
  if (old && old.textContent === code) return
  if (old) old.remove()
  const script = page.createElement('script')
  script.id = 'card-menu-script'
  script.textContent = code
  page.head.append(script)
})()
