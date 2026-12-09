import QtQuick
import "../NotificationLogic.js" as NotificationLogic
import "../Preferences.js" as Preferences
import "../BrowserIdentity.js" as BrowserIdentity
import "../kit"

Item {
  id: queue

  // The service owns notification rows and files. This component owns their
  // display order, the overflow queue, and the clocks that advance both.

  required property ListModel popupModel
  required property var preferences
  required property string helper
  required property var busyKeys
  required property var handledKeys
  required property bool keyboardMode
  required property string keyboardKey
  required property bool expanded
  required property var isQuiet
  required property var suppressForFullscreen
  required property var durationFor

  signal removeRequested(var keys, string reason)
  signal persistRequested(var row)

  BrowserIcons {
    id: browserIcons
    helper: queue.helper
    onUpdated: queue.scheduleRebuild()
  }

  property var displayGroups: []
  property var lifetimes: ({})
  property var hoveredKeys: ({})
  property bool rebuildPending: false

  function scheduleRebuild() {
    if (rebuildPending)
      return
    rebuildPending = true
    Qt.callLater(function () {
      queue.rebuildPending = false
      queue.rebuildGroups()
    })
  }

  // ---------------------------------------------------- overflow queue
  //
  // At most visibleLimit cards show. The others stay in popupModel, with their
  // popup files (marked `queued`), and wait for a slot: a card that leaves the
  // screen (dismissed, expired, handled) makes room for the next. Which card
  // shows, waits or goes first is NotificationLogic.planStack's priority:
  // criticals first, the newest first (a newer one rotates the oldest back
  // into the queue), then the other cards in arrival order, with one slot
  // kept for those when visibleLimit is 2 or more. A non-critical card that
  // waits preferences.maxWaitSec goes to history (waitingSince, waitAging).
  // A waiting card's timer starts when it shows, and it joins the bottom of
  // the stack, so the cards on screen (and the one under the pointer) do not
  // move for it.
  readonly property int queueLimit: 100
  readonly property int maxFitLimit: 10
  // Keys of the cards on screen and of the waiting cards, as of the last rebuild.
  property var shownKeys: ({})
  property var waitingKeys: ({})
  // Absolute display deadlines of cards that showed after waiting (restart survival).
  property var shownDeadlines: ({})
  // Arrival times that differ from a key's timestamp (a replacement keeps its turn).
  property var arrivals: ({})
  // When each waiting card started waiting (planStack waitingSince): a
  // non-critical card that waits preferences.maxWaitSec goes to history, so no
  // flood can keep a later card waiting for longer. Saved in its popup file.
  property var waitingSince: ({})
  // Rebuilds when the next waiting card reaches its maximum wait; stopped
  // while no non-critical card waits.
  Timer {
    id: waitAging
    repeat: false
    onTriggered: queue.scheduleRebuild()
  }
  // Stack order of the cards on screen (planStack ranks); higher is higher up.
  property var displayRanks: ({})
  property double rankTop: 0
  property double rankBottom: 0
  // When each card on screen showed (planStack since); the last shown waits first.
  property var shownSince: ({})
  property double sinceSeq: 0
  // Rows a history replay showed; they never wait.
  property var replayKeys: ({})
  // The waiting cards' group keys, in queue order.
  property var waitingGroups: []
  // How many cards fit the screen height; lowered by a window's fitCards.
  property int fitLimit: maxFitLimit
  property bool fitRetry: false
  readonly property int visibleLimit: Math.max(1, Math.min(preferences.maxVisible, fitLimit))

  // Hold while hovered, as stock 4.5 holds its deck (plugins/notifications/
  // Service.qml, held and heldTooLong): while the pointer is over a stack, a
  // new card, critical or not, waits in the queue instead of entering it, so
  // nothing on screen moves under the pointer. When the pointer leaves, or
  // holdMaxMs after the first card was held, the held cards show as the new
  // arrivals they are: on top, newest first, criticals by planStack's rules.
  // A held card's timer starts when it shows, like any waiting card's.
  // NotificationLogic.heldArrivals decides which cards are held.
  property var pointerStacks: []
  readonly property bool pointerHolds: pointerStacks.length > 0
  property var heldKeys: ({})
  property int heldCount: 0
  // Held cards let go, shown on the next rebuild as new arrivals (on top), not
  // as cards from the queue (at the bottom).
  property var releasedKeys: ({})
  // Nothing waits forever: stock's 30 s. Tests shorten it.
  property int holdMaxMs: 30000
  Timer {
    id: holdTooLong
    interval: queue.holdMaxMs
    running: queue.heldCount > 0
    onTriggered: queue.releaseHeld()
  }

  // A stack window reports whether the pointer is over it.
  function holdArrivals(stack, over) {
    let next = pointerStacks.filter(function (item) {
      return item !== stack
    })
    if (over)
      next.push(stack)
    if (next.length === pointerStacks.length && (!over || pointerStacks.indexOf(stack) >= 0))
      return
    pointerStacks = next
    if (!pointerHolds)
      releaseHeld()
  }

  function releaseHeld() {
    if (!heldCount)
      return
    for (let key in heldKeys)
      releasedKeys[key] = true
    heldKeys = ({})
    heldCount = 0
    scheduleRebuild()
  }

  // Cards that must keep their slot: under the pointer, acting or keyboard-selected.
  function pinnedGroup(group, hovered) {
    if (busyKeys[group.key] || (keyboardMode && keyboardKey === group.key))
      return true
    return group.keys.some(function (key) {
      return !!hovered[key]
    })
  }

  // A history replay and the empty-history message show now or not at all.
  function canWait(group) {
    return group.originalId >= 0 && !group.keys.every(function (key) {
      return !!queue.replayKeys[key]
    })
  }

  // The window's stack does not fit the screen: show at most `count` cards.
  function limitToFit(count) {
    if (count < 1 || count >= visibleLimit)
      return
    fitLimit = count
    scheduleRebuild()
  }

  function resetFit() {
    if (fitLimit === maxFitLimit)
      return
    fitLimit = maxFitLimit
    scheduleRebuild()
  }

  function rebuildGroups() {
    let planNow = Date.now(), maxWait = preferences.maxWaitSec * 1000
    let rows = [], rowsByKey = {}, aged = []
    for (let i = 0; i < popupModel.count; i++) {
      let row = Object.assign({}, popupModel.get(i))
      let key = NotificationLogic.imageStem(row)
      if (NotificationLogic.waitingExpired(row.urgency, waitingSince[key], planNow, maxWait)) {
        aged.push(key)
        continue
      }
      rows.push(row)
      rowsByKey[key] = row
    }
    if (aged.length)
      removeRequested(aged, "expire")
    let groups = Preferences.groups(rows, preferences.groupDuplicates, preferences.browserGrouping, BrowserIdentity)
    let candidates = []
    for (let g = 0; g < groups.length; g++) {
      let group = groups[g]
      let onScreen = group.keys.some(function (key) {
        return !!queue.shownKeys[key]
      })
      // Fullscreen suppression archives any card. DND and snoozes archive a
      // card that has not shown yet, as they do a new arrival.
      if (suppressForFullscreen(group.urgency) || (!onScreen && canWait(group) && isQuiet(group))) {
        removeRequested(group.keys, "dismiss")
        continue
      }
      if (group.keys.length > 100) {
        removeRequested(group.keys.slice(100), "dismiss")
        group.keys = group.keys.slice(0, 100)
      }
      candidates.push(group)
    }
    if (fitRetry) {
      fitRetry = false
      if (fitLimit < maxFitLimit)
        fitLimit++
    }
    let hovered = {}
    for (let hoverKey in hoveredKeys)
      if (hoveredKeys[hoverKey])
        hovered[hoverKey.slice(hoverKey.indexOf("|") + 1)] = true
    let held = NotificationLogic.heldArrivals(candidates, {
      holding: pointerHolds,
      shown: shownKeys,
      waiting: waitingKeys,
      held: heldKeys,
      released: releasedKeys,
      canWait: canWait
    })
    // Released cards plan as new arrivals, so they show on top.
    let planWaiting = waitingKeys
    if (Object.keys(releasedKeys).length) {
      planWaiting = Object.assign({}, waitingKeys)
      for (let releasedKey in releasedKeys)
        delete planWaiting[releasedKey]
      releasedKeys = ({})
    }
    heldKeys = held
    heldCount = Object.keys(held).length
    let plan = NotificationLogic.planStack(candidates, {
      limit: visibleLimit,
      shown: shownKeys,
      waiting: planWaiting,
      ranks: displayRanks,
      since: shownSince,
      seq: sinceSeq,
      arrivals: arrivals,
      top: rankTop,
      bottom: rankBottom,
      queueLimit: queueLimit,
      now: planNow,
      maxWait: maxWait,
      waitingSince: waitingSince,
      pinned: function (group) {
        return queue.pinnedGroup(group, hovered)
      },
      canWait: canWait,
      held: function (group) {
        return group.keys.every(function (key) {
          return !!held[key]
        })
      }
    })
    rankTop = plan.top
    rankBottom = plan.bottom
    sinceSeq = plan.seq
    waitingSince = plan.waitingSince
    if (plan.nextAging > 0) {
      waitAging.interval = Math.max(50, Math.ceil(plan.nextAging - planNow) + 10)
      waitAging.restart()
    } else
      waitAging.stop()
    // Replays that did not fit leave; past the queue bound the oldest
    // non-critical waiting card goes to history.
    plan.dropped.forEach(function (group) {
      queue.removeRequested(group.keys, "dismiss")
    })
    if (plan.evicted.length)
      removeRequested(plan.evicted, "dismiss")

    let now = Date.now(), nextShown = {}, nextWaiting = {}, changed = []
    for (let v = 0; v < plan.visible.length; v++) {
      let shown = plan.visible[v]
      shown.favicon = preferences.useBrowserFavicons ? browserIcons.source(shown) : ""
      let duration = durationFor(shown)
      for (let k = 0; k < shown.keys.length; k++) {
        let key = shown.keys[k]
        nextShown[key] = true
        displayRanks[key] = plan.ranks[v]
        shownSince[key] = plan.since[v]
        if (lifetimes[key] === undefined)
          lifetimes[key] = duration
        // It shows after waiting: its full display time starts now.
        if (waitingKeys[key]) {
          if (duration > 0)
            shownDeadlines[key] = now + duration
          changed.push(key)
        }
      }
    }
    for (let w = 0; w < plan.waiting.length; w++) {
      for (let q = 0; q < plan.waiting[w].keys.length; q++) {
        let waitingKey = plan.waiting[w].keys[q]
        nextWaiting[waitingKey] = true
        // Back in the queue (or never shown): the clock starts again when it shows.
        delete lifetimes[waitingKey]
        delete displayRanks[waitingKey]
        delete shownSince[waitingKey]
        delete shownDeadlines[waitingKey]
        if (!waitingKeys[waitingKey])
          changed.push(waitingKey)
      }
    }
    shownKeys = nextShown
    waitingKeys = nextWaiting
    // Persist the change (`queued`, or the new deadline) so a restart restores it.
    for (let c = 0; c < changed.length; c++) {
      let changedRow = rowsByKey[changed[c]]
      if (changedRow && changedRow.originalId >= 0 && !replayKeys[changed[c]] && !handledKeys[changed[c]] && !busyKeys[changed[c]])
        persistRequested(changedRow)
    }
    if (!plan.visible.length)
      fitLimit = maxFitLimit
    let waiting = plan.waiting.map(function (group) {
      return group.key
    })
    if (JSON.stringify(waiting) !== JSON.stringify(waitingGroups))
      waitingGroups = waiting
    displayGroups = plan.visible
    if (preferences.useBrowserFavicons)
      browserIcons.warm(plan.visible)
  }

  function remainingFor(group) {
    if (!group)
      return 0
    // A duplicate stack stays visible until its last member expires.
    return group.keys.reduce(function (remaining, key) {
      return Math.max(remaining, Number(queue.lifetimes[key]) || 0)
    }, 0)
  }

  // One clock keeps expiry and the line in sync without per-card timers. It
  // runs per frame only while the timeout line is drawn and motion is allowed;
  // otherwise a 200 ms tick is enough for expiry.
  readonly property bool anyTimed: displayGroups.some(function (group) {
    return queue.durationFor(group) > 0
  })
  readonly property bool smoothClock: anyTimed && preferences.showTimeoutIndicator && !FoamyMotion.reduceMotion
  FrameAnimation {
    running: queue.smoothClock
    onTriggered: queue.advanceLifetimes(frameTime * 1000)
  }
  Timer {
    interval: 200
    repeat: true
    running: queue.anyTimed && !queue.smoothClock
    property double last: 0
    onRunningChanged: last = Date.now()
    onTriggered: {
      let now = Date.now()
      queue.advanceLifetimes(now - last)
      last = now
    }
  }

  function advanceLifetimes(elapsedMs) {
    if (elapsedMs <= 0 || keyboardMode || expanded)
      return
    let expired = [], advanced = false
    let hoverKeys = Object.keys(hoveredKeys)
    for (let i = 0; i < displayGroups.length; i++) {
      let group = displayGroups[i]
      let hovered = hoverKeys.some(function (k) {
        return k.endsWith("|" + group.key) && queue.hoveredKeys[k]
      })
      if (hovered || busyKeys[group.key])
        continue
      if (durationFor(group) <= 0)
        continue
      for (let j = 0; j < group.keys.length; j++) {
        let key = group.keys[j]
        lifetimes[key] -= elapsedMs
        advanced = true
        if (lifetimes[key] <= 0)
          expired.push(key)
      }
    }
    // In-place map updates need one signal per tick for the card bindings.
    if (advanced)
      lifetimesChanged()
    if (expired.length)
      removeRequested(expired, "expire")
  }

  // An in-place update restarts the card's display time, and with it the
  // deadline a restart judges a card by that showed after waiting. An update
  // that no longer expires (e.g. now critical) drops that deadline, or a
  // restart after it would archive the card. A waiting card's clock has not
  // started; the rebuild clears its lifetime again.
  function restartLifetime(key, duration) {
    lifetimes[key] = duration
    if (!shownKeys[key] && !shownDeadlines[key])
      return
    setDisplayDeadline(key, duration, Date.now())
  }

  function setDisplayDeadline(key, duration, now) {
    if (duration > 0)
      shownDeadlines[key] = now + duration
    else
      delete shownDeadlines[key]
  }

  // A replacement keeps the shown card's slot or the waiting card's turn.
  function takePlace(row, previous) {
    let key = NotificationLogic.imageStem(row)
    let place = previous
    if (shownKeys[key])
      place = {
        shown: true,
        rank: displayRanks[key],
        since: shownSince[key]
      }
    else if (!place && waitingKeys[key])
      place = {
        shown: false,
        arrival: arrivals[key] !== undefined ? arrivals[key] : Number(row.timestamp),
        waitingSince: waitingSince[key],
        held: !!heldKeys[key],
        released: !!releasedKeys[key]
      }
    forgetPlacement(key)
    return place
  }

  // A replacement updates the card it replaces in place: it keeps that card's
  // spot on screen, or its turn in the overflow queue (held while hovered too).
  function inheritPlace(snapshot, place) {
    if (!place)
      return
    let key = NotificationLogic.imageStem(snapshot)
    if (place.shown) {
      shownKeys[key] = true
      if (place.rank !== undefined)
        displayRanks[key] = place.rank
      if (place.since !== undefined)
        shownSince[key] = place.since
      return
    }
    waitingKeys[key] = true
    arrivals[key] = place.arrival
    if (place.waitingSince !== undefined)
      waitingSince[key] = place.waitingSince
    if (place.held)
      heldKeys[key] = true
    if (place.released)
      releasedKeys[key] = true
    persistRequested(snapshot)
  }

  // Overflow-queue state of a card that left popupModel.
  function forgetPlacement(key) {
    delete shownKeys[key]
    delete waitingKeys[key]
    delete shownDeadlines[key]
    delete arrivals[key]
    delete waitingSince[key]
    delete displayRanks[key]
    delete shownSince[key]
    delete replayKeys[key]
    delete heldKeys[key]
    delete releasedKeys[key]
  }

  function retire(key) {
    delete lifetimes[key]
    if (shownKeys[key])
      fitRetry = true
    forgetPlacement(key)
  }

  function restorePlacement(key, waitStart, replay) {
    if (replay)
      replayKeys[key] = true
    else if (waitStart) {
      waitingKeys[key] = true
      waitingSince[key] = waitStart
    } else
      shownKeys[key] = true
  }
}
