// The server owns decisions and styles; this view owns pointer gestures and DOM lifecycle.
const app = document.querySelector("#app");
const main = document.querySelector("main");
const footer = document.querySelector(".stagebox-footer");
const navigation = document.querySelector(".stagebox-navigation");
const bar = document.querySelector(".stagebox-status-bar");
const footerSize = new ResizeObserver(() => {
  document.documentElement.style.setProperty(
    "--stagebox-footer-height",
    `${footer.getBoundingClientRect().height}px`,
  );
});
footerSize.observe(footer);
const announcement = document.querySelector("#action-status");
const status = document.querySelector("#connection-status");
let state,
  signature,
  holdTimer,
  shield,
  source,
  destroyed = false;
let requests = Promise.resolve();
let revision = -1;
let streamGeneration = 0;

function element(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function clearHold() {
  clearTimeout(holdTimer);
  holdTimer = undefined;
  bar.classList.remove("stagebox-status-bar--holding");
}

function action(intent, label) {
  requests = requests.then(async () => {
    if (destroyed) return;
    const generation = streamGeneration;
    try {
      const response = await fetch("/api/actions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(intent),
      });
      if (!response.ok) throw Error("Action failed");
      const next = await response.json();
      if (generation !== streamGeneration) return;
      render(next);
      if (!next.accepted) {
        announcement.textContent =
          "Could not complete request. Check the controller and power status.";
      } else if (
        [
          "startScene",
          "openMixer",
          "setMixerOption",
          "stopLayer",
          "stopAll",
          "togglePower",
          "allPowerOff",
          "qlcRestart",
        ].includes(intent.action)
      ) {
        announcement.textContent = `${label} requested.`;
      }
    } catch {
      if (generation === streamGeneration) disconnected();
    }
  });
  return requests;
}

function ripple(el, event) {
  if (el.disabled || matchMedia("(prefers-reduced-motion: reduce)").matches)
    return;
  const rect = el.getBoundingClientRect();
  const x = event ? event.clientX - rect.left : rect.width / 2;
  const y = event ? event.clientY - rect.top : rect.height / 2;
  const size =
    2 * Math.hypot(Math.max(x, rect.width - x), Math.max(y, rect.height - y));
  // Bound the effect to one ripple, even during rapid repeated taps.
  el.querySelector(".stagebox-button__ripple")?.remove();
  const ink = element("span", "stagebox-button__ripple");
  ink.setAttribute("aria-hidden", "true");
  ink.style.width = ink.style.height = `${size}px`;
  ink.style.left = `${x}px`;
  ink.style.top = `${y}px`;
  ink.addEventListener("animationend", () => ink.remove(), { once: true });
  ink.addEventListener("animationcancel", () => ink.remove(), { once: true });
  el.append(ink);
}

function button(label, intent, className = "", presentation) {
  const el = element("button", className, label);
  el.type = "button";
  el.dataset.intent = JSON.stringify(intent);
  if (presentation) {
    el.style.backgroundColor = presentation.color;
    el.style.color = presentation.textColor;
    if (presentation.borderColor) {
      el.classList.add("stagebox-button--outlined");
      el.style.setProperty(
        "--stagebox-button-border",
        presentation.borderColor,
      );
    }
  }
  el.addEventListener("pointerdown", (event) => {
    if (el.disabled || !event.isPrimary || event.button !== 0) return;
    el.classList.add("stagebox-button--pressed");
    ripple(el, event);
  });
  for (const name of [
    "pointerup",
    "pointerleave",
    "pointercancel",
    "lostpointercapture",
  ])
    el.addEventListener(name, () =>
      el.classList.remove("stagebox-button--pressed"),
    );
  el.addEventListener("keydown", (event) => {
    if (!event.repeat && ["Enter", " "].includes(event.key)) ripple(el);
  });
  el.addEventListener("click", () => action(intent, label));
  return el;
}

function section(title) {
  const group = element("section", "stagebox-section");
  if (title) group.append(element("h2", "stagebox-section__title", title));
  return group;
}

function backButton(actionName = "home", label = "Back") {
  return button(label, { action: actionName }, "stagebox-button--back");
}

function homeControl(id, label, intent) {
  const presentation = state.sections
    .flatMap((group) => group.buttons)
    .find((control) => control.id === id);
  return button(label, intent, "", presentation);
}

function pageTitle(title) {
  return element("h1", "stagebox-page-title", title);
}

function controls(sections) {
  const root = element("div", "stagebox-lights");
  const reason = sections
    .flatMap((group) => group.buttons)
    .find((b) => !b.enabled && b.disabledReason)?.disabledReason;
  const reasonId = "stagebox-control-reason";
  if (reason) {
    const description = element("p", "stagebox-control-reason", reason);
    description.id = reasonId;
    root.append(description);
  }
  const zones = new Map();
  for (const config of sections) {
    let group;
    if (config.zone) {
      if (!zones.has(config.zone)) {
        const zone = section(config.zoneLabel);
        zones.set(config.zone, zone);
        root.append(zone);
      }
      const zone = zones.get(config.zone);
      zone.append(element("h3", "stagebox-section__title", config.title));
      group = element("div", "stagebox-lights__brightness");
      zone.append(group);
    } else {
      group = section(config.title);
      root.append(group);
    }
    group.style.setProperty(
      "--stagebox-option-count",
      String(config.buttons.length),
    );
    for (const b of config.buttons) {
      const el = button(b.label, b.intent, "stagebox-lights__btn", b);
      if (b.ariaLabel) el.setAttribute("aria-label", b.ariaLabel);
      if (b.swatches) {
        el.classList.add("stagebox-palette");
        const stripe = element("span", "stagebox-palette__stripe");
        stripe.setAttribute("aria-hidden", "true");
        for (const colour of b.swatches) {
          const swatch = element("span");
          swatch.style.backgroundColor = colour;
          stripe.append(swatch);
        }
        el.append(stripe);
      }
      if ("active" in b) el.setAttribute("aria-pressed", String(b.active));
      if (!b.enabled && b.disabledReason)
        el.setAttribute("aria-describedby", reasonId);
      if (b.feedback !== undefined) {
        el.classList.add("stagebox-lights__btn--feedback");
        const label = element("span", "stagebox-lights__label", b.label);
        const feedback = element(
          "span",
          "stagebox-lights__feedback",
          b.feedback,
        );
        feedback.id = `stagebox-scene-feedback-${b.id}`;
        el.replaceChildren(label, feedback);
        if (b.feedback && b.enabled)
          el.setAttribute("aria-describedby", feedback.id);
      }
      el.disabled = !b.enabled;
      group.append(el);
    }
  }
  return root;
}

function home() {
  const root = element("div", "stagebox-home");
  root.append(
    pageTitle("Home"),
    button("Sound", { action: "sound" }, "stagebox-home__xl"),
    button("Lights", { action: "lights" }, "stagebox-home__xl"),
  );
  const off = element("div", "stagebox-home__off");
  off.append(
    homeControl("stop-all", "All off", { action: "allPowerOff" }),
    homeControl("help", "Help", { action: "showHelp" }),
  );
  root.append(off);
  return root;
}

function lights() {
  const root = controls(state.lightingSections);
  root.prepend(pageTitle("Lights"));
  root.append(backButton());
  return !state.availability.lighting
    ? serviceBlind(root, "Lighting", state.unavailableMessage)
    : root;
}

function mixer() {
  const root = controls(state.mixerSections);
  root.classList.add("stagebox-mixer");
  root.prepend(pageTitle("Colour mixer"));
  root.append(backButton("lights"));
  return root;
}

function sound() {
  const root = controls(state.soundSections);
  root.prepend(pageTitle("Sound"));
  if (state.audioShutdown) {
    const status = element("p", "", "Fading output before shutdown…");
    status.setAttribute("role", "status");
    root.append(status);
  }
  root.append(bluetooth(), backButton());
  return state.availability.sound
    ? root
    : serviceBlind(
        root,
        "Sound",
        "Sound controls are unavailable. Please ask a member of our team for help.",
      );
}

function serviceBlind(content, service, message) {
  content.inert = true;
  content.setAttribute("aria-hidden", "true");
  const root = element("div");
  const blind = element("section", "stagebox-service-blind");
  blind.setAttribute("aria-label", `${service} unavailable`);
  const panel = element("div", "stagebox-service-blind__panel");
  const notice = element("div");
  notice.setAttribute("role", "alert");
  notice.append(
    pageTitle(`${service} unavailable`),
    element("p", "stagebox-service-blind__message", message),
    element(
      "p",
      "stagebox-service-blind__message",
      "Controls will return automatically when the service recovers.",
    ),
  );
  panel.append(notice, backButton());
  blind.append(panel);
  // Keep the visible heading and navigation first in keyboard/document order.
  root.append(blind, content);
  return root;
}

function phoneName(device) {
  // BlueZ can supply the hardware address as the alias.
  return device.name &&
    !/^(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}$/i.test(device.name)
    ? device.name
    : "your device";
}

function connectionProgress(bt) {
  if (bt.candidate) return "Connecting to " + phoneName(bt.candidate) + "…";
  return bt.message.includes("timed out") ? bt.message : "";
}

function pairingDialog() {
  const name = element("strong");
  const dialog = element("dialog", "stagebox-pairing");
  const title = element("h2", "stagebox-section__title", "Pairing mode");
  title.id = "pairing-title";
  dialog.setAttribute("aria-labelledby", title.id);
  const instructions = element("div");
  instructions.id = "pairing-instructions";
  dialog.setAttribute("aria-describedby", instructions.id);
  instructions.append(
    element("p", "", "Open Bluetooth settings on your device and select"),
    name,
    element("p", "", "Tap Pair if prompted. No PIN is needed."),
  );
  const progress = element("p");
  progress.setAttribute("role", "status");
  const countdown = element("p", "stagebox-bluetooth__countdown");
  const cancel = button("Cancel", { action: "bluetoothCancel" });

  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    cancel.click();
  });
  dialog.append(title, instructions, progress, countdown, cancel);
  return {
    get open() {
      return dialog.open;
    },
    close() {
      dialog.close();
      dialog.remove();
      progress.textContent = "";
    },
    update(bt) {
      if (name.textContent !== bt.name) name.textContent = bt.name;
      countdown.textContent = bt.remaining + " seconds remaining";
      cancel.disabled = !bt.actions.bluetoothCancel;
      if (!dialog.open) {
        app.append(dialog);
        dialog.showModal();
      }
      const message = connectionProgress(bt);
      if (progress.textContent !== message) progress.textContent = message;
    },
  };
}

// Keep the live region mounted across redraws of the Sound page.
const pairing = pairingDialog();

function bluetooth() {
  const bt = state.bluetooth;
  const root = section("Bluetooth");
  root.classList.add("stagebox-bluetooth");
  const status = element("p", "stagebox-bluetooth__status");
  status.setAttribute("role", "status");
  root.append(status);
  const warning = [
    ["Bluetooth action failed", "Bluetooth action failed. Please try again."],
    [
      "Bluetooth cleanup failed",
      "Could not disconnect the device. Sound is muted while we retry.",
    ],
    [
      "Bluetooth audio unavailable",
      "Bluetooth audio is unavailable. Please try again.",
    ],
  ].find(([prefix]) => bt.message.startsWith(prefix))?.[1];
  if (warning) {
    status.textContent = warning;
    if (bt.device)
      root.append(element("p", "", "Connected to " + phoneName(bt.device)));
  } else if (!bt.available) status.textContent = "Bluetooth is unavailable.";
  else if (bt.busy) status.textContent = "Please wait…";
  else if (bt.device) {
    status.textContent = "Connected to " + phoneName(bt.device);
    if (!bt.audioReady)
      root.append(
        element(
          "p",
          "",
          bt.connectable ? "Waiting for audio…" : "Sound is unavailable.",
        ),
      );
  } else if (!bt.connectable)
    status.textContent = bt.powerReady
      ? "The sound output is not ready. Please wait and try again."
      : "Turn sound power on and wait for it to be ready before connecting a device.";
  else if (bt.message.includes("requires a PIN"))
    status.textContent = bt.message;
  else if (connectionProgress(bt)) status.textContent = connectionProgress(bt);
  else if (bt.remembered)
    status.textContent =
      "Paired before? Select “" +
      bt.name +
      "” in your Bluetooth settings to reconnect.";
  else status.textContent = "Tap Connect device to pair your phone.";
  const connect = button(bt.device ? "Disconnect device" : "Connect device", {
    action: bt.device ? "bluetoothDisconnect" : "bluetoothConnect",
  });
  connect.disabled =
    !bt.actions[bt.device ? "bluetoothDisconnect" : "bluetoothConnect"];
  root.append(connect);
  return root;
}

function pin() {
  const pad = element("div", "stagebox-pin-pad");
  pad.append(pageTitle("Maintenance"));
  pad.append(element("p", "stagebox-pin-display", state.pinDisplay));
  const grid = element("div", "stagebox-pin-grid");
  for (const digit of "1234567890")
    grid.append(
      button(digit, { action: "pinDigit", digit }, "stagebox-pin-key"),
    );
  pad.append(grid, button("Clear", { action: "pinClear" }, "stagebox-pin-key"));
  const controls = element("div", "stagebox-pin-actions");
  controls.append(
    button("Cancel", { action: "pinCancel" }, "stagebox-button--danger"),
    button("OK", { action: "pinSubmit" }, "stagebox-button--success"),
  );
  pad.append(controls);
  return pad;
}

function help() {
  const root = element("div", "stagebox-help");
  root.append(pageTitle("Help"));
  root.append(
    element(
      "p",
      "stagebox-help__lead",
      "This control panel lets you adjust the stage lighting in our Main Hall. To use it, tap the name of the scene you want to be active.",
    ),
  );
  root.append(
    element(
      "p",
      "stagebox-help__lead stagebox-help__more",
      "For more help or information, ask a member of our team or scan this QR Code.",
    ),
  );
  if (state.help.qrDataUrl) {
    const frame = element("div", "stagebox-help__qr");
    const image = element("img", "stagebox-help__qr-img");
    image.alt = "QR code for more help";
    image.src = state.help.qrDataUrl;
    frame.append(image);
    root.append(frame);
  }
  root.append(backButton());
  return root;
}

function maintenance() {
  const root = element("div");
  root.append(pageTitle("Maintenance"));
  const statusSection = section("Status");
  const info = element("div", "stagebox-maint-info");
  for (const [key, label] of [
    ["uptime", "Uptime"],
    ["ip", "IP address"],
  ]) {
    const row = element("p", "stagebox-maint-info__row");
    row.append(
      element("span", "stagebox-maint-info__label", label),
      element("span", "stagebox-maint-info__value", state.hostInfo[key]),
    );
    info.append(row);
  }
  statusSection.append(info);
  statusSection.append(button("System checks", { action: "showChecks" }));
  const audioSection = section("Audio test");
  const audio = state.audioTest;
  const controls = element("div", "stagebox-audio-controls");
  const choices = [
    ["Left", "audioTestLeft"],
    ["Right", "audioTestRight"],
    ["Centre", "audioTestCentre"],
    ["Both", "audioTestBoth"],
    ["Music", "audioTestMusic"],
  ];
  for (const [label, actionName] of choices) {
    const el = button(label, { action: actionName }, "stagebox-audio-btn");
    el.disabled = !audio.configured || audio.playing;
    controls.append(el);
  }
  const stop = button("Stop", { action: "audioStop" }, "stagebox-audio-btn");
  stop.disabled = !audio.configured || !audio.playing;
  controls.append(stop);
  const status = element(
    "p",
    "stagebox-audio-status",
    audio.message ||
      (audio.configured
        ? "Choose left, right, centre or both for a 10-second white-noise test, or play the full reference music clip."
        : "Audio output is not configured."),
  );
  status.setAttribute("role", "status");
  audioSection.append(controls, status);
  const systemSection = section("System");
  if (state.health.checks.some((check) => check.id === "dmx")) {
    systemSection.append(
      button(
        "Restart QLC",
        { action: "qlcRestartConfirm" },
        "stagebox-button--danger",
      ),
    );
  }
  systemSection.append(
    button(
      "Restart system",
      { action: "restartConfirm" },
      "stagebox-button--danger",
    ),
  );
  const bluetoothSection = section("Bluetooth");
  const bt = state.bluetooth;
  bluetoothSection.append(
    element(
      "p",
      "",
      `${bt.remembered} saved device${bt.remembered === 1 ? "" : "s"}.`,
    ),
  );
  const forget = button("Forget all devices", { action: "bluetoothForgetAll" });
  forget.disabled = !bt.actions.bluetoothForgetAll;
  bluetoothSection.append(forget, element("p", "", bt.message));
  root.append(
    statusSection,
    audioSection,
    bluetoothSection,
    systemSection,
    backButton(),
  );
  return root;
}

function restart() {
  const root = element("div", "stagebox-reboot-confirm");
  root.append(
    element(
      "h1",
      "stagebox-reboot-confirm__title",
      "Restart the lighting box?",
    ),
  );
  root.append(
    element(
      "p",
      "stagebox-reboot-confirm__body",
      "The touchscreen and lighting controls will be unavailable for several minutes while the Raspberry Pi reboots.",
    ),
  );
  root.append(
    button("Cancel", { action: "restartCancel" }),
    button("Reboot now", { action: "reboot" }, "stagebox-button--danger"),
  );
  return root;
}

function qlcRestart() {
  const root = element("div", "stagebox-reboot-confirm");
  root.append(
    element("h1", "stagebox-reboot-confirm__title", "Restart QLC+?"),
    element(
      "p",
      "stagebox-reboot-confirm__body",
      "Lighting output will stop briefly while QLC+ restarts. This only works in live run mode; programming mode is not restarted. DMX output will be checked before lighting controls are restored.",
    ),
    button("Cancel", { action: "qlcRestartCancel" }),
    button("Restart QLC", { action: "qlcRestart" }, "stagebox-button--danger"),
  );
  return root;
}

function checks() {
  const root = element("div");
  root.append(pageTitle("System checks"));
  for (const check of state.health.checks) {
    const row = section(check.label);
    row.append(
      element(
        "p",
        check.ok ? "stagebox-check--ok" : "stagebox-check--failed",
        check.ok ? "OK" : "Failed",
      ),
      element("p", "", check.detail),
      element(
        "p",
        "stagebox-check__time",
        check.checkedAt === null
          ? "Not checked yet"
          : `Last checked: ${new Date(check.checkedAt).toLocaleString()}`,
      ),
    );
    root.append(row);
  }
  root.append(backButton("maintenance", "Back to maintenance"));
  return root;
}

function wakeShield() {
  if (shield) return;
  clearHold();
  shield = element("button", "stagebox-wake-shield-page");
  shield.type = "button";
  shield.setAttribute("aria-label", "Wake display");
  shield.addEventListener("pointerdown", (event) => {
    event.stopPropagation();
    event.preventDefault();
  });
  // Keep the shield until the completed click, swallowing the entire first touch.
  shield.addEventListener("click", (event) => {
    event.stopPropagation();
    event.preventDefault();
    action({ action: "wake" });
  });
  document.body.append(shield);
}

function focusPage(preventScroll) {
  const heading = main.querySelector("h1") ?? main;
  heading.tabIndex = -1;
  heading.focus({ preventScroll });
}

function render(next) {
  if (destroyed || next.revision < revision) return;
  revision = next.revision;
  const pageChanged = state?.page !== next.page;
  state = next;
  status.textContent = state.health.summary;
  bar.classList.toggle(
    "stagebox-status-bar--compact",
    state.page === "Lighting" &&
      state.lightingSections.some(({ buttons }) =>
        buttons.some(({ feedback }) => feedback !== undefined),
      ),
  );
  bar.classList.toggle("connected", state.health.ok);
  bar.classList.toggle("disconnected", !state.health.ok);
  bar.classList.toggle("stagebox-status-bar--locked", state.pinOpen);
  main.inert = navigation.inert = bar.inert = state.page === "Wake shield";
  if (state.pinOpen) clearHold();
  if (state.page === "Wake shield") wakeShield();
  else if (shield) {
    shield.remove();
    shield = undefined;
  }
  const path = `/dashboard/${state.paths[state.page]}`;
  if (location.pathname !== path) history.replaceState(null, "", path);
  const nextSignature = JSON.stringify([
    state.page,
    state.sections
      .flatMap((group) => group.buttons)
      .filter((control) => control.id === "stop-all" || control.id === "help"),
    state.lightingSections,
    state.mixerSections,
    state.soundSections,
    state.connected,
    state.availability,
    state.pinDisplay,
    state.hostInfo,
    state.audioShutdown,
    state.audioTest,
    { ...state.bluetooth, remaining: undefined },
    state.help,
    state.unavailableMessage,
    state.health.checks.some((check) => check.id === "dmx"),
    state.page === "System checks"
      ? state.health.checks.map((check) => ({
          ...check,
          checkedAt:
            check.checkedAt === null
              ? null
              : Math.floor(check.checkedAt / 60000),
        }))
      : null,
  ]);
  if (signature === nextSignature) {
    if (pairing.open) pairing.update(state.bluetooth);
    return;
  }
  signature = nextSignature;
  const pages = {
    Home: home,
    Sound: sound,
    Lighting: lights,
    "Colour mixer": mixer,
    Help: help,
    "PIN entry": pin,
    Maintenance: maintenance,
    "System checks": checks,
    "Restart confirm": restart,
    "QLC restart confirm": qlcRestart,
    "Lighting unavailable": lights,
  };
  const focused = app.contains(document.activeElement)
    ? document.activeElement
    : null;
  const focusedIntent = focused?.dataset.intent;
  const content =
    state.page === "Wake shield" ? element("div") : pages[state.page]();
  const backButtons = [...content.querySelectorAll(".stagebox-button--back")];
  const back = backButtons.find((el) => !el.closest("[inert]"));
  for (const el of backButtons) el.remove();
  const wasPairing = pairing.open;
  const showPairing =
    state.page === "Sound" &&
    state.availability.sound &&
    state.bluetooth.pairing;
  if (wasPairing && !showPairing) pairing.close();
  main.replaceChildren(content);
  navigation.replaceChildren(...(back ? [back] : []));
  navigation.hidden = !back;
  if (shield) {
    shield.focus();
    return;
  }
  if (showPairing) {
    pairing.update(state.bluetooth);
    return;
  }
  if (wasPairing && !pageChanged && state.availability.sound) {
    main.querySelector(".stagebox-bluetooth button:enabled")?.focus();
    if (main.contains(document.activeElement)) return;
  }
  if (!pageChanged && focused) {
    const control = focusedIntent
      ? [...app.querySelectorAll("button")].find(
          (el) =>
            el.dataset.intent === focusedIntent &&
            !el.disabled &&
            !el.closest("[inert]"),
        )
      : null;
    if (control) {
      control.focus({ preventScroll: true });
      return;
    }
  }
  if (pageChanged || focused) {
    focusPage(!pageChanged);
  }
}

function disconnected() {
  streamGeneration++;
  clearHold();
  status.textContent = "Connection lost — reconnecting…";
  bar.classList.add("disconnected");
  bar.classList.remove("connected");
  const focusedButton =
    app.contains(document.activeElement) &&
    document.activeElement.tagName === "BUTTON";
  if (pairing.open) pairing.close();
  for (const el of app.querySelectorAll("button")) el.disabled = true;
  if (focusedButton) focusPage(true);
  signature = undefined;
}

bar.addEventListener("pointerdown", () => {
  if (state?.pinOpen || shield || destroyed) return;
  clearHold();
  bar.classList.add("stagebox-status-bar--holding");
  holdTimer = setTimeout(() => {
    clearHold();
    action({ action: "openPin" });
  }, 5000);
});
for (const name of ["pointerup", "pointerleave", "pointercancel"])
  bar.addEventListener(name, clearHold);

function destroy() {
  destroyed = true;
  clearHold();
  source?.close();
  footerSize.disconnect();
  shield?.remove();
  document.querySelector("#app").replaceChildren();
}
window.stagebox = { destroy };
window.addEventListener("pagehide", destroy, { once: true });

try {
  const response = await fetch("/api/state");
  if (!response.ok) throw Error("State unavailable");
  render(await response.json());
  source = new EventSource("/api/events");
  source.addEventListener("open", () => {
    // A restarted server can begin at a lower revision; old requests belong to the previous stream.
    streamGeneration++;
    revision = -1;
  });
  source.addEventListener("message", (event) => render(JSON.parse(event.data)));
  source.addEventListener("error", disconnected);
} catch {
  disconnected();
}
