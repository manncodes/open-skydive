;(() => {
  'use strict'
  // A file opened in Explorer has no service or session. Keep the startup help visible.
  if (location.protocol === 'file:') return
  const $ = (id) => document.getElementById(id)
  const task = $('task'),
    dock = $('dock'),
    panel = document.querySelector('aside')
  const paths = {
    zoom: 'M16 16l5 5M3 10.5a7.5 7.5 0 1 0 15 0 7.5 7.5 0 0 0-15 0M7 10.5h7M10.5 7v7',
    cursor: 'M4 3l16 8-7 2-3 7Z M13 13l7 7',
    history: 'M3 11a9 9 0 1 1 2 7M3 4v7h6M12 7v5l3 2',
    expand: 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5',
    shrink: 'M4 9h5V4M15 4v5h5M20 15h-5v5M9 20v-5H4',
    settings:
      'M3 7h4m6 0h8M3 17h9m6 0h3M7 7a3 3 0 1 1 6 0 3 3 0 0 1-6 0M12 17a3 3 0 1 1 6 0 3 3 0 0 1-6 0',
    pause: 'M9 6v12M15 6v12',
    play: 'M7 5v14l11-7Z',
    stop: 'M7 7h10v10H7Z',
    close: 'M6 6l12 12M6 18 18 6',
    arrow: 'M12 20V4m-7 7 7-7 7 7',
    mic: 'M9 6a3 3 0 0 1 6 0v6a3 3 0 1 1-6 0ZM5 11v1a7 7 0 0 0 14 0v-1M12 19v3',
    reset: 'M3 10a9 9 0 1 1 2 8M3 4v6h6',
    power: 'M12 3v9M7 6a8 8 0 1 0 10 0',
  }
  function icon(el, name, title) {
    el.querySelector('svg')?.remove()
    el.insertAdjacentHTML(
      'afterbegin',
      '<svg viewBox="0 0 24 24" stroke="currentColor" stroke-width="' +
        (name === 'pause' ? 3 : 1.8) +
        '" stroke-linecap="round" stroke-linejoin="round" fill="' +
        (['play', 'stop'].includes(name) ? 'currentColor' : 'none') +
        '" aria-hidden="true"><path d="' +
        paths[name] +
        '"/></svg>',
    )
    label(el, title)
  }
  function label(el, title) {
    el.title = title
    el.setAttribute('aria-label', title)
  }
  for (const el of document.querySelectorAll('[data-icon]'))
    icon(el, el.dataset.icon, el.title || el.textContent)
  const headers = { 'X-Session': document.querySelector('meta[name=session]').content }
  let state,
    disabled = false,
    posting = 0,
    cycle = 0,
    noticeTimer,
    closed = false,
    hideResult = false
  let recording,
    dictating = false,
    manual = false,
    waiting = false,
    rfb,
    live = false,
    viewerPort,
    retry = 0,
    frames = [],
    lastLog = ''
  let RFB
  import('/novnc/core/rfb.js')
    .then((module) => (RFB = module.default))
    .catch(() => {
      RFB = null
    })
  function notice(message, ms = 3500) {
    clearTimeout(noticeTimer)
    $('notice').textContent = message
    $('notice').hidden = !message
    if (ms) noticeTimer = setTimeout(() => notice('', 0), ms)
  }
  async function post(op, data = {}) {
    posting++
    cycle++
    try {
      const audio = op === 'voice'
      const response = await fetch('/' + op, {
        method: 'POST',
        headers: {
          ...headers,
          'Content-Type': audio ? 'application/octet-stream' : 'application/json',
        },
        body: audio ? data : JSON.stringify(data),
      })
      const result = await response.json()
      if (!response.ok) throw Error(result.error || 'Refresh this page to reconnect.')
      if (op !== 'voice') await sync()
      return result
    } catch (e) {
      notice(e.message)
      return null
    } finally {
      posting--
      updateForm()
    }
  }
  async function sync() {
    if (closed) return
    const ticket = ++cycle
    try {
      const res = await fetch('/state', { headers, signal: AbortSignal.timeout(4500) })
      if (res.status === 403) {
        location.reload()
        return
      }
      if (!res.ok) throw Error('Server error')
      const s = await res.json()
      if (ticket !== cycle || closed) return
      const prev = state
      state = s
      disabled = false
      if (prev?.busy && !s.busy) hideResult = false
      if (s.busy && !s.paused && (manual || waiting)) release()
      if (waiting && !s.inflight && (!s.busy || s.paused)) take()
      viewer(s.view)
      render()
      if (!prev) openRunLink()
    } catch (err) {
      if (closed || ticket !== cycle) return
      console.error(err)
      disabled = true
      release()
      updateForm()
      $('system').textContent = 'Disconnected'
      document.body.classList.remove('ready')
      notice('Connection lost. Check that the local server is running.', 3000)
    }
  }
  async function loop() {
    if (!posting || dictating) await sync()
    if (!closed) setTimeout(loop, document.hidden ? 1600 : state?.busy ? 170 : 650)
  }
  function viewer(view) {
    if (viewerPort !== view?.port) {
      viewerPort = view?.port
      live = false
      retry = 0
      frames = []
      release()
      magnify(false)
      focusPoint = null
      const old = rfb
      rfb = null
      old?.disconnect()
      $('stream').replaceChildren()
      $('fallback').hidden = true
    }
    if (!view || rfb || RFB === undefined || Date.now() < retry) return
    if (!RFB) {
      fallback()
      return
    }
    const client = (rfb = new RFB($('stream'), 'ws://127.0.0.1:' + view.port, {
      credentials: { password: view.password },
      shared: true,
    }))
    client.viewOnly = true
    client.scaleViewport = true
    client.resizeSession = false
    client.focusOnClick = false
    client.background = 'transparent'
    // noVNC 1.7 calls flip once per complete framebuffer update. Do not count browser paints.
    const display = client._display
    if (display?.flip) {
      const flip = display.flip.bind(display)
      display.flip = (...args) => {
        frames.push(performance.now())
        return flip(...args)
      }
    }
    client.addEventListener('connect', () => {
      if (client !== rfb) return
      live = true
      $('fallback').hidden = true
      render()
    })
    client.addEventListener('disconnect', () => {
      if (client !== rfb || closed) return
      rfb = null
      live = false
      release()
      retry = Date.now() + 6000
      fallback()
    })
  }
  let fetching = false
  async function fallback() {
    if (fetching || live || !state?.ready || closed) return
    fetching = true
    try {
      const res = await fetch('/screen', { headers })
      if (res.status === 200 && !live) {
        const img = $('fallback'),
          src = URL.createObjectURL(await res.blob())
        URL.revokeObjectURL(img.src)
        img.src = src
        img.hidden = live
      }
    } catch {
      // The display and the control server can go away together on power off.
    } finally {
      fetching = false
      if (!live && !closed) setTimeout(fallback, 850)
    }
  }
  function fold(compact) {
    dock.classList.toggle('compact', compact)
    label($('fold'), compact ? 'Show prompt · Ctrl+Space' : 'Minimize prompt · Ctrl+Space')
    if (!compact) task.focus()
  }
  function release() {
    waiting = manual = false
    if (rfb) {
      rfb.blur()
      rfb.viewOnly = true
      rfb.focusOnClick = false
    }
  }
  let zoom = false,
    focusPoint
  function magnify(on, point) {
    zoom = on
    $('stream').classList.toggle('zoomed', on)
    const canvas = $('stream').querySelector('canvas')
    $('zoom').setAttribute('aria-pressed', on)
    label($('zoom'), on ? 'Fit desktop' : 'Zoom into the desktop')
    if (!canvas) return
    if (!on) {
      canvas.style.transform = ''
      return
    }
    const [x, y] = point || focusPoint || [500, 500]
    const width = canvas.clientWidth,
      height = canvas.clientHeight
    const scale = 1.9
    function pan(n, len, box) {
      const bound = Math.max(0, (len * scale - box) / 2)
      return Math.min(bound, Math.max(-bound, (0.5 - n / 999) * len * scale))
    }
    canvas.style.transform =
      'translate(' +
      pan(x, width, $('stream').clientWidth) +
      'px,' +
      pan(y, height, $('stream').clientHeight) +
      'px) scale(' +
      scale +
      ')'
  }
  $('zoom').onclick = () => magnify(!zoom)
  $('stream').addEventListener('pointermove', (e) => {
    if (!zoom || manual) return
    const box = $('stream').getBoundingClientRect()
    magnify(true, [
      ((e.clientX - box.left) / box.width) * 999,
      ((e.clientY - box.top) / box.height) * 999,
    ])
  })
  window.addEventListener('resize', () => {
    if (zoom) magnify(true)
  })
  function take() {
    if (!live || !state?.ready || (state.busy && !state.paused) || state.inflight) return
    magnify(false)
    waiting = false
    manual = true
    rfb.viewOnly = false
    rfb.focusOnClick = true
    fold(true)
    rfb.focus()
    notice('You control Ubuntu · Ctrl+Space to type a task', 2300)
  }
  async function takeover() {
    if (!live || disabled || !state?.ready || waiting) return
    if (manual) {
      release()
      fold(false)
      render()
      return
    }
    if (state.busy && !state.paused) {
      if (!(await post('pause'))) return
    }
    waiting = true
    if (state.inflight) notice('Waiting for the current Ubuntu command to finish…')
    take()
    render()
  }
  $('stream').addEventListener(
    'pointerdown',
    (e) => {
      if (!panel.hidden) {
        drawer()
        return
      }
      if (!dictating && !manual && live && state?.ready) {
        e.preventDefault()
        e.stopPropagation()
        takeover()
      }
    },
    true,
  )
  $('control').onclick = takeover
  $('fold').onclick = () => !dictating && fold(!dock.classList.contains('compact'))
  function updateForm() {
    $('send').disabled =
      disabled ||
      !state?.ready ||
      !task.value.trim() ||
      dictating ||
      posting > 0 ||
      state?.status === 'Stopping'
    $('shortcut').hidden = !!task.value || dictating || state?.busy
    task.placeholder = dictating
      ? recording
        ? 'Listening… tap the waveform to finish'
        : 'Preparing dictation…'
      : state?.busy
        ? 'Change direction or add a detail…'
        : 'What should I do in Ubuntu?'
    task.style.height = 'auto'
    task.style.height = Math.max(24, task.scrollHeight) + 'px'
  }
  task.oninput = updateForm
  $('bar').onsubmit = async (e) => {
    e.preventDefault()
    if ($('send').disabled) return
    const text = task.value.trim(),
      limit = $('limit').value === '' ? null : Number($('limit').value)
    if (!$('limit').checkValidity() || (limit !== null && !Number.isSafeInteger(limit))) {
      drawer('settings')
      $('limit').focus()
      notice('Enter a positive whole number or leave the limit blank.')
      return
    }
    release()
    hideResult = false
    drawer()
    const op = state.busy ? 'steer' : 'run'
    const request = post(op, { task: text, limit })
    updateForm()
    if (await request) {
      if (task.value.trim() === text) task.value = ''
      task.focus()
      updateForm()
    }
  }
  task.onkeydown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault()
      $('bar').requestSubmit()
    }
  }
  $('pause').onclick = async () => {
    if (state.paused) {
      release()
      fold(false)
      await post('resume')
    } else await post('pause')
  }
  $('stop').onclick = () => {
    waiting = false
    post('stop')
  }
  $('dismiss').onclick = () => {
    hideResult = true
    render()
  }
  let esc = -Infinity
  window.addEventListener(
    'keydown',
    (e) => {
      if (e.repeat || document.querySelector('dialog[open]')) return
      if (e.ctrlKey && e.code === 'Space') {
        e.preventDefault()
        e.stopImmediatePropagation()
        if (manual) release()
        if (dictating) return
        fold(document.activeElement === task && !dock.classList.contains('compact'))
        render()
      } else if (e.key === 'Escape') {
        if (state?.busy && performance.now() - esc < 1000) {
          e.preventDefault()
          e.stopImmediatePropagation()
          $('stop').click()
          notice('Stopping…', 1200)
          esc = -Infinity
          return
        }
        esc = performance.now()
        if (!panel.hidden) drawer()
        else if (state?.busy) {
          notice('Press Esc again to stop', 1000)
          e.preventDefault()
          e.stopImmediatePropagation()
        } else if (!manual && !dictating) fold(true)
      }
    },
    true,
  )
  let album = [],
    frameIndex = 0,
    frameUrl = '',
    archiveTicket = 0,
    deleteTimer,
    selectedRun
  function clearAlbum() {
    archiveTicket++
    album = []
    selectedRun = null
    if (frameUrl) URL.revokeObjectURL(frameUrl)
    frameUrl = ''
    $('runFrame').removeAttribute('src')
    $('largeFrame').removeAttribute('src')
    $('frameDialog').close()
  }
  function historyView(saved, requested) {
    clearAlbum()
    $('liveActivity').hidden = saved
    $('archive').hidden = !saved
    $('currentTab').setAttribute('aria-pressed', !saved)
    $('savedTab').setAttribute('aria-pressed', saved)
    panel.scrollTop = 0
    if (saved) listRuns(requested)
  }
  $('currentTab').onclick = () => historyView(false)
  $('savedTab').onclick = $('backToRuns').onclick = () => historyView(true)
  function elem(tag, body) {
    const el = document.createElement(tag)
    el.textContent = body
    return el
  }
  const stamp = (r) =>
    new Date(r.created).toLocaleString([], {
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    })
  const runMeta = (r) =>
    [r.status, r.step + ' steps', (r.elapsedMs / 1000).toFixed(1) + 's'].join(' · ')
  async function savedData(path) {
    const res = await fetch('/runs' + path, { headers, cache: 'no-store' })
    if (!res.ok) throw Error('Saved run unavailable.')
    return res.json()
  }
  async function listRuns(requested) {
    const ticket = ++archiveTicket,
      box = $('savedList')
    $('runDetail').hidden = true
    box.hidden = false
    box.textContent = 'Loading runs…'
    try {
      const runs = await savedData('')
      if (ticket !== archiveTicket) return
      if (requested === 'latest') requested = runs[0]?.id
      if (requested && runs.some((r) => r.id === requested)) return showRun(requested)
      if (requested) notice('This run is no longer available.')
      box.textContent = ''
      if (!runs.length)
        box.append(elem('p', 'No saved runs yet. Check Local run history in Settings.'))
      for (const r of runs) {
        const btn = elem('button', '')
        btn.append(
          elem('small', stamp(r) + ' · ' + r.model + (r.parentId ? ' · Resumed' : '')),
          elem('strong', r.task),
          elem('span', runMeta(r)),
        )
        btn.onclick = () => showRun(r.id)
        box.append(btn)
      }
    } catch {
      if (ticket === archiveTicket) box.textContent = 'Could not load run history.'
    }
  }
  async function selectFrame(i) {
    if (!album.length || i < 0 || i >= album.length) return
    frameIndex = i
    const evt = album[i],
      ticket = ++archiveTicket
    if (frameUrl) URL.revokeObjectURL(frameUrl)
    frameUrl = ''
    $('runFrame').removeAttribute('src')
    $('largeFrame').removeAttribute('src')
    $('prevFrame').disabled = $('largePrev').disabled = i === 0
    $('nextFrame').disabled = $('largeNext').disabled = i === album.length - 1
    $('frameInfo').textContent = $('largeInfo').textContent =
      (evt.kind === 'final' ? 'Final' : evt.kind === 'import' ? 'Recovered' : 'Step ' + evt.step) +
      ' · ' +
      (i + 1) +
      ' / ' +
      album.length
    try {
      const res = await fetch('/runs/' + $('runDetail').dataset.id + '/' + evt.frame, { headers })
      if (!res.ok) throw Error()
      const blob = await res.blob()
      if (ticket !== archiveTicket) return
      frameUrl = URL.createObjectURL(blob)
      $('runFrame').src = $('largeFrame').src = frameUrl
    } catch {
      if (ticket === archiveTicket) notice('Could not load this frame.')
    }
  }
  $('prevFrame').onclick = $('largePrev').onclick = () => selectFrame(frameIndex - 1)
  $('nextFrame').onclick = $('largeNext').onclick = () => selectFrame(frameIndex + 1)
  $('enlarge').onclick = () => {
    if (frameUrl) $('frameDialog').showModal()
  }
  $('closeFrame').onclick = () => $('frameDialog').close()
  $('frameDialog').onkeydown = (e) => {
    if (e.key === 'ArrowLeft') selectFrame(frameIndex - 1)
    if (e.key === 'ArrowRight') selectFrame(frameIndex + 1)
  }
  async function showRun(id) {
    clearAlbum()
    const ticket = archiveTicket
    try {
      const r = await savedData('/' + id)
      if (ticket !== archiveTicket) return
      $('savedList').hidden = true
      $('runDetail').hidden = false
      $('runDetail').dataset.id = id
      $('runGoal').textContent = r.task
      selectedRun = r
      $('originRun').hidden = !r.resumedFrom
      if (r.resumedFrom) {
        $('originRun').textContent = '← Original run · Through step ' + r.resumedFrom.step
        $('originRun').onclick = () => showRun(r.resumedFrom.id)
      }
      $('resumeNote').value = ''
      $('moreSteps').value = $('limit').value
      const steps = [
        ...new Set(r.events.map((e) => e.step).filter((n) => n > 0 && n < r.step)),
      ].sort((a, b) => b - a)
      $('through').replaceChildren(
        new Option('End of run', r.step),
        ...steps.map((n) => new Option('Step ' + n, n)),
      )
      updateResume()
      $('runStatus').textContent =
        stamp(r) +
        ' · ' +
        r.model +
        ' · ' +
        r.pace +
        ' · ' +
        runMeta(r) +
        (r.imported ? ' · Recovered from the previous session' : '') +
        (r.internet ? ' · Online' : '')
      if (r.repetitionChecks != null)
        $('runStatus').textContent += ' · Repetition checks ' + (r.repetitionChecks ? 'on' : 'off')
      $('runId').textContent = 'Run ' + id
      $('forget').disabled = state.busy && state.runId === id
      $('forget').textContent = 'Delete run'
      clearTimeout(deleteTimer)
      const log = $('runLog')
      log.replaceChildren()
      album = r.events.filter((e) => e.frame)
      $('runPreview').hidden = !album.length
      if (album.length) selectFrame(album.length - 1)
      for (const e of r.events) {
        const li = elem('li', '')
        li.dataset.kind = e.kind
        const title =
          {
            executed: 'Executed',
            notice: 'Notice',
            decision: e.tool === 'verified' ? 'Verified' : 'Decision',
            control: 'Control',
            retry: 'Retry',
            error: 'Error',
            observation: 'Observation',
            final: 'Result',
            import: 'Recovered',
          }[e.kind] || e.kind
        li.append(
          elem(
            'small',
            ['Step ' + e.step, title, r.imported ? '' : (e.ms / 1000).toFixed(1) + 's']
              .filter(Boolean)
              .join(' · '),
          ),
        )
        if (e.frame) {
          const btn = elem('button', e.text + ' ↗')
          btn.onclick = () => {
            selectFrame(album.indexOf(e))
            panel.scrollTop = 0
          }
          li.append(btn)
        } else {
          li.append(document.createTextNode(e.text))
          const info = [
            ...(e.actions || []),
            e.returncode != null ? 'exit ' + e.returncode : '',
            e.durationMs != null ? e.durationMs + ' ms' : '',
            e.decision ? e.decision + 's decision' : '',
            e.tokens ? e.tokens + ' tokens' : '',
          ].filter(Boolean)
          if (info.length) li.append(elem('small', info.join(' · ')))
        }
        log.append(li)
      }
      panel.scrollTop = 0
    } catch {
      notice('Could not load this run.')
      historyView(true)
    }
  }
  function updateResume() {
    const r = selectedRun
    if (!r) return
    $('continueForm').hidden = r.status === 'Running'
    $('continueRun').disabled =
      disabled || !state.ready || !state.desktopId || state.busy || posting > 0 || dictating
    const older = !r.desktopId || r.desktopId !== state.desktopId
    const help = [
      state.busy ? 'Finish the active task first.' : '',
      older ? 'Ubuntu may have restarted. Check that your files are still here.' : '',
      'Uses the live desktop. Earlier steps limit context only. No rewind or replay.',
      state.recording === 'off'
        ? 'History is off. This continuation won’t be saved.'
        : 'Saves a separate run.',
      r.pace !== state.pace ? 'Current pace · ' + state.pace : '',
    ]
      .filter(Boolean)
      .join(' ')
    if ($('resumeHelp').textContent !== help) $('resumeHelp').textContent = help
  }
  $('through').onchange = () => {
    const n = Number($('through').value)
    const frame = album.findIndex((e) => e.step > n)
    if (album.length) selectFrame(frame < 0 ? album.length - 1 : frame)
  }
  $('continueForm').onsubmit = async (e) => {
    e.preventDefault()
    if (!selectedRun || state.busy || posting || $('continueRun').disabled) return
    const limit = $('moreSteps').value === '' ? null : Number($('moreSteps').value)
    if (limit !== null && !Number.isSafeInteger(limit)) {
      notice('Enter a positive whole number or leave the limit blank.')
      return
    }
    const data = {
      id: selectedRun.id,
      through: Number($('through').value),
      limit,
      note: $('resumeNote').value.trim(),
      desktopId: state.desktopId,
    }
    release()
    $('continueRun').disabled = true
    const result = await post('continue', data)
    if (result) {
      hideResult = false
      if (location.hash.startsWith('#run='))
        history.replaceState(null, '', location.pathname + location.search)
      historyView(false)
      if (!state.pending) fold(false)
      render()
    } else updateResume()
  }
  function openSaved(id) {
    if (!id) return
    if (panel.hidden || $('activity').hidden) drawer('history')
    historyView(true, id)
  }
  $('resumeLast').onclick = () => openSaved(state.runId)
  $('currentOrigin').onclick = () => openSaved(state.parentId)
  $('copyRun').onclick = async () => {
    try {
      await navigator.clipboard.writeText(location.origin + '/#run=' + $('runDetail').dataset.id)
      notice('Local run link copied.')
    } catch {
      notice('Select the run ID to copy it.')
    }
  }
  function openRunLink() {
    const match = /^#run=(latest|\d{8}-\d{6}-[0-9a-f]{8})$/.exec(location.hash)
    if (!match || !state) return
    openSaved(match[1])
  }
  window.addEventListener('hashchange', openRunLink)
  $('forget').onclick = async () => {
    const btn = $('forget')
    if (btn.textContent !== 'Confirm delete') {
      btn.textContent = 'Confirm delete'
      deleteTimer = setTimeout(() => {
        btn.textContent = 'Delete run'
      }, 4000)
      return
    }
    const id = $('runDetail').dataset.id
    if (await post('forget', { id })) historyView(true)
  }
  for (const btn of document.querySelectorAll('[data-save]'))
    btn.onclick = () => post('recording', { mode: btn.dataset.save })
  function drawer(mode) {
    const open =
      mode &&
      ($('title').textContent !== (mode === 'history' ? 'Activity' : 'Settings') || panel.hidden)
    panel.hidden = !open
    if (open && mode === 'history') historyView(false)
    else clearAlbum()
    for (const key of ['history', 'settings'])
      $(key).setAttribute('aria-pressed', !!open && key === mode)
    if (open) {
      $('title').textContent = mode === 'history' ? 'Activity' : 'Settings'
      $('activity').hidden = mode !== 'history'
      $('preferences').hidden = mode !== 'settings'
      panel.scrollTop = 0
    }
  }
  $('history').onclick = $('summary').onclick = () => drawer('history')
  $('settings').onclick = () => drawer('settings')
  $('close').onclick = () => drawer()
  $('expand').onclick = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen()
      else await document.body.requestFullscreen()
    } catch {
      notice('Full screen is unavailable in this browser.')
    }
  }
  document.onfullscreenchange = () => {
    const full = !!document.fullscreenElement
    icon($('expand'), full ? 'shrink' : 'expand', full ? 'Exit full screen' : 'Full screen')
    $('expand').blur()
  }
  for (const el of document.querySelectorAll('[data-quant]'))
    el.onclick = () => post('engine', { quant: el.dataset.quant })
  for (const el of document.querySelectorAll('[data-pace]'))
    el.onclick = () => post('pace', { pace: el.dataset.pace })
  for (const el of document.querySelectorAll('[data-repetition]'))
    el.onclick = () => {
      const enabled = el.dataset.repetition === 'on'
      if (enabled !== state.repetitionChecks) post('repetition', { enabled })
    }
  for (const el of document.querySelectorAll('[data-network]'))
    el.onclick = async () => {
      const enabled = el.dataset.network === 'on'
      if (enabled === state.internet) return
      if (await post('network', { enabled }))
        notice(enabled ? 'Connecting Ubuntu to the internet…' : 'Internet access off')
    }
  $('approve').onclick = async () => {
    const id = state.pending?.id
    if (!id) return
    $('approve').disabled = true
    await post('approve', { id })
    $('approve').disabled = false
  }
  const dialog = document.querySelector('dialog')
  $('cancel').onclick = () => dialog.close()
  for (const op of ['power', 'reset'])
    $(op).onclick = () => {
      const title = op === 'power' ? 'Power off' : 'Reset desktop'
      $('question').textContent = title + '?'
      $('confirm').textContent = title
      dialog.showModal()
      $('confirm').onclick = async () => {
        dialog.close()
        drawer()
        release()
        fold(false)
        if (op === 'power') closed = true
        if (!(await post(op))) {
          if (closed) {
            closed = false
            loop()
          }
          return
        }
        if (closed) {
          if (recording?.state === 'recording') recording.stop()
          rfb?.disconnect()
          $('stream').replaceChildren()
          $('loading').hidden = false
          $('boot').textContent = 'Powered off'
          $('detail').textContent = 'Restart the local server to begin again.'
          $('system').textContent = 'Offline'
          dock.hidden = true
          document.body.className = ''
          document.querySelector('nav').hidden = true
        }
      }
    }
  function showTarget(point) {
    const canvas = $('stream').querySelector('canvas')
    if (!canvas || !live || !point || manual) return
    focusPoint = point
    if (zoom) magnify(true, point)
    const rect = canvas.getBoundingClientRect(),
      box = $('stream').getBoundingClientRect()
    const x = rect.left + (point[0] / 999) * rect.width,
      y = rect.top + (point[1] / 999) * rect.height
    if (!state.pending && y > box.bottom - 180 && Math.abs(x - box.left - box.width / 2) < 320)
      dock.classList.add('top')
    if (y < box.top + 180) dock.classList.remove('top')
    const ring = $('ring')
    const parent = ring.parentElement.getBoundingClientRect()
    ring.style.left = x - parent.left + 'px'
    ring.style.top = y - parent.top + 'px'
    ring.hidden = true
    void ring.offsetWidth
    ring.hidden = false
    setTimeout(() => {
      ring.hidden = true
    }, 950)
  }
  function render() {
    const s = state
    if (!s || closed) return
    for (const el of document.querySelectorAll('[data-save]')) {
      el.disabled = s.busy || !s.recording
      el.setAttribute('aria-pressed', s.recording === el.dataset.save)
    }
    $('saveHint').textContent =
      s.historyError ||
      'Activity → Saved runs keeps up to 30 tasks or 256 MB locally. Prompts and Ubuntu screenshots can contain private data. Change between tasks.'
    $('forget').disabled = s.busy && s.runId === $('runDetail').dataset.id
    $('resumeLast').hidden = s.busy || !s.runId || !s.desktopId
    $('currentOrigin').hidden = !s.parentId
    if (selectedRun?.status === 'Running' && (!s.busy || s.runId !== selectedRun.id))
      showRun(selectedRun.id)
    else updateResume()
    const active = s.busy && !s.paused,
      latest = s.events.at(-1),
      last = s.events.findLast((e) => e.decision)
    document.body.classList.toggle('ready', s.ready)
    document.body.classList.toggle('working', active && !s.pending)
    $('loading').hidden = (live || !$('fallback').hidden) && !s.error
    $('boot').textContent = s.error
      ? 'Could not start Open Skydive'
      : s.desktop === 'Ready'
        ? 'Connecting display'
        : s.desktop
    $('detail').textContent = s.error || s.engine + ' · ' + s.model
    $('zoom').disabled = !live || manual
    $('review').hidden = !s.pending
    if (s.pending && $('commands').dataset.review !== s.pending.id) {
      $('commands').dataset.review = s.pending.id
      $('commands').textContent = s.pending.actions.join('\n\n')
      if (!panel.hidden) drawer()
    }
    $('paceHelp').textContent =
      {
        fast: 'Short waits between actions. Choose Review before a task to approve every action batch.',
        follow: 'See the pointer target before each click and give apps more time to respond.',
        review:
          'Inspect and approve each proposed batch of Ubuntu commands. Screenshots and completion reports run automatically.',
      }[s.pace] + (s.busy ? ' Changes apply at the next decision.' : '')
    $('control').disabled = !s.ready || !live || waiting || dictating
    $('control').setAttribute('aria-pressed', manual)
    $('control').querySelector('span').textContent = manual ? 'Release control' : 'Take control'
    label($('control'), manual ? 'Release control' : 'Take control of Ubuntu')
    $('system').textContent = s.error
      ? 'Needs attention'
      : !s.ready
        ? s.desktop === 'Ready'
          ? s.model
          : s.desktop
        : manual
          ? 'You control Ubuntu'
          : s.busy
            ? s.status
            : live
              ? 'Ubuntu desktop'
              : $('fallback').hidden
                ? 'Connecting'
                : 'Preview only'
    $('progress').hidden = (!s.busy && (!s.task || hideResult)) || !s.ready
    $('stop').hidden = $('pause').hidden = !s.busy
    $('dismiss').hidden = s.busy
    if (!active || s.pending) dock.classList.remove('top')
    if ($('pause').dataset.mode !== String(s.paused)) {
      icon($('pause'), s.paused ? 'play' : 'pause', s.paused ? 'Resume task' : 'Pause task')
      $('pause').dataset.mode = String(s.paused)
    }
    $('count').textContent = s.busy
      ? s.paused
        ? 'Paused'
        : 'Step ' + s.step + (s.limit == null ? '' : ' / ' + s.limit)
      : s.status
    $('summaryText').textContent =
      s.status === 'Stopping'
        ? 'Waiting for the current step…'
        : s.paused
          ? s.inflight
            ? 'Finishing command…'
            : 'Resume or send a correction'
          : latest?.text || s.task
    $('summary').title = $('summaryText').textContent
    $('reset').disabled = s.busy
    $('models').hidden = s.quant === 'BF16'
    for (const el of document.querySelectorAll('[data-repetition]')) {
      el.disabled = s.busy || s.repetitionChecks == null
      el.setAttribute('aria-pressed', s.repetitionChecks === (el.dataset.repetition === 'on'))
    }
    $('repetitionHint').textContent =
      (s.repetitionChecks
        ? 'Stop on repeated text, duplicate writes or repeated actions.'
        : 'The agent can repeat text and actions indefinitely. Press Esc twice to stop.') +
      (s.busy ? ' Change between tasks.' : '')
    for (const el of document.querySelectorAll('[data-network]')) {
      el.disabled = !s.ready || s.internet == null
      el.setAttribute('aria-pressed', s.internet === (el.dataset.network === 'on'))
    }
    $('networkHint').textContent =
      s.networkError ||
      (s.internet == null
        ? 'Internet control unavailable.'
        : s.internet
          ? 'Ubuntu apps and the agent can access the web. This setting is saved.'
          : 'Ubuntu is offline. You can still control the desktop.')
    const profile = {
      Q4: 'Smallest weights',
      Q5: 'Default',
      Q6: 'Higher precision',
      Q8: 'Highest precision',
      BF16: 'Official SGLang',
    }
    $('modelHint').textContent =
      profile[s.quant] +
      ' · ' +
      s.engine +
      ' · ' +
      s.model +
      (s.busy && s.models.length ? ' · Switch between tasks.' : '')
    for (const el of document.querySelectorAll('[data-quant]')) {
      el.hidden = !s.models.includes(el.dataset.quant)
      el.disabled = s.busy || s.model === 'Loading model'
      el.setAttribute('aria-pressed', el.dataset.quant === s.quant)
    }
    for (const el of document.querySelectorAll('[data-pace]'))
      el.setAttribute('aria-pressed', el.dataset.pace === s.pace)
    $('elapsed').textContent = s.elapsed + 's'
    $('latency').textContent = last ? last.decision.toFixed(2) + 's' : '—'
    $('rate').textContent = last?.tps ? last.tps + ' t/s' : '—'
    $('performance').hidden = !last
    if (last) {
      $('captureType').textContent =
        last.observation === 'shell' ? 'Shell output' : (last.observation || s.capture) + ' capture'
      $('captureTime').textContent = last.capture + ' ms'
      $('prefillRow').hidden = $('decodeRow').hidden = !last.tokens
      $('prefillTime').textContent = last.prefill + ' ms'
      $('decodeTime').textContent = last.decode + ' ms · ' + last.tokens + ' tokens'
      $('cadence').textContent = s.elapsedMs
        ? (
            ((s.decisionCount ?? s.events.filter((e) => e.decision).length) * 1000) /
            s.elapsedMs
          ).toFixed(2) + ' decisions/s'
        : '—'
    }
    $('engine').textContent = s.engine
    frames = frames.filter((t) => t > performance.now() - 2000)
    $('refresh').textContent = live
      ? frames.length
        ? frames.length / 2 + ' updates/s'
        : 'Display idle'
      : 'Preview'
    $('goal').textContent =
      s.task || 'Try asking the agent to open Text Editor and type exactly "Hello from Ubuntu".'
    const key = [s.runId, s.task, s.step, s.events.length, latest?.text].join('|')
    if (key !== lastLog) {
      lastLog = key
      if (active) showTarget(latest?.point)
      const list = $('log')
      list.replaceChildren()
      for (const event of [...s.events].reverse()) {
        const li = document.createElement('li'),
          meta = document.createElement('small')
        meta.textContent =
          event.tool === 'user'
            ? 'You'
            : 'Step ' +
              event.step +
              (event.tool === 'bash' ? ' · Shell' : event.tool ? ' · Desktop' : '') +
              (event.seconds ? ' · ' + event.seconds + 's' : '')
        li.append(meta, document.createTextNode(event.text))
        list.append(li)
      }
    }
    updateForm()
  }
  const mic = $('mic')
  function resetVoice() {
    recording = null
    dictating = false
    mic.disabled = false
    mic.replaceChildren()
    mic.classList.remove('listening')
    icon(mic, 'mic', 'Dictate in English on this PC')
    updateForm()
  }
  mic.onclick = async () => {
    if (recording) {
      if (recording.state === 'recording') recording.stop()
      return
    }
    if (dictating) return
    if (state?.busy && !state.paused) {
      if (!(await post('pause'))) return
      notice('Task paused for dictation. Send the correction or resume.', 3000)
    }
    let stream, ctx, timer
    dictating = true
    mic.disabled = true
    updateForm()
    function cleanup() {
      clearTimeout(timer)
      stream?.getTracks().forEach((t) => t.stop())
      ctx?.close()
    }
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder)
        throw Error('Use a browser with microphone support.')
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (closed) {
        cleanup()
        return
      }
      ctx = new AudioContext()
      const meter = ctx.createAnalyser()
      meter.fftSize = 256
      ctx.createMediaStreamSource(stream).connect(meter)
      const chunks = [],
        rec = new MediaRecorder(stream, { audioBitsPerSecond: 64000 })
      rec.ondataavailable = (e) => chunks.push(e.data)
      rec.onstop = async () => {
        cleanup()
        if (closed) return
        mic.disabled = true
        notice('Transcribing on this PC…', 0)
        const result = await post('voice', new Blob(chunks))
        resetVoice()
        if (result?.text) {
          task.value = (task.value.trim() + ' ' + result.text).trim().slice(0, 4000)
          fold(false)
          updateForm()
          notice('Review the text and press Enter to send.')
        } else if (result) notice('No speech detected. Try again.')
      }
      rec.start()
      recording = rec
      mic.disabled = false
      mic.classList.add('listening')
      label(mic, 'Finish dictation')
      timer = setTimeout(() => {
        if (rec.state === 'recording') rec.stop()
      }, 45000)
      const wave = document.createElement('canvas')
      wave.width = 52
      wave.height = 48
      mic.replaceChildren(wave)
      const g = wave.getContext('2d'),
        buf = new Uint8Array(meter.frequencyBinCount)
      function draw() {
        if (rec.state !== 'recording') return
        meter.getByteFrequencyData(buf)
        g.clearRect(0, 0, 52, 48)
        g.fillStyle = 'white'
        for (let i = 0; i < 7; i++) {
          const h = 6 + buf[i * 3 + 1] / 7
          g.fillRect(3 + i * 7, 24 - h / 2, 4, h)
        }
        requestAnimationFrame(draw)
      }
      draw()
      updateForm()
      notice('Listening · Tap the waveform to finish', 0)
    } catch (error) {
      cleanup()
      resetVoice()
      notice(
        error.name === 'NotAllowedError'
          ? 'Microphone access is off. You can still type.'
          : error.message,
      )
    }
  }
  $('launchHelp').hidden = true
  document.querySelector('header').hidden = false
  document.querySelector('main').hidden = false
  task.focus()
  loop()
})()
