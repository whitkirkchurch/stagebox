// Runs in the page: elements whose overflow hides or scrolls content that does not fit.
export function findClipped(slack) {
  const intended = new Set([document.documentElement, document.body]);
  const clipped = [];
  for (const el of document.querySelectorAll("body *")) {
    if (intended.has(el) || el.closest("svg")) continue;
    const { overflowY, display, visibility } = getComputedStyle(el);
    if (
      overflowY === "visible" ||
      display === "none" ||
      visibility === "hidden"
    )
      continue;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 1 || rect.height <= 1) continue;
    const hidden = el.scrollHeight - el.clientHeight;
    if (hidden > slack) {
      clipped.push(
        `${el.tagName.toLowerCase()}.${String(el.className).trim().split(/\s+/).join(".")} hides ${hidden}px`,
      );
    }
  }
  return clipped;
}

// Runs in the page: whether the last content control clears the footer after scrolling to the end.
export function lastControlClearOfStatusBar() {
  window.scrollTo(0, document.documentElement.scrollHeight);
  const buttons = [...document.querySelectorAll(".stagebox-page button")];
  const bar = document.querySelector(".stagebox-footer");
  if (!buttons.length || !bar) return "no buttons or status bar found";
  const last = buttons[buttons.length - 1].getBoundingClientRect();
  const barTop = bar.getBoundingClientRect().top;
  return last.bottom <= barTop && last.top >= 0
    ? null
    : `last button spans ${last.top}-${last.bottom}, status bar starts at ${barTop}`;
}

// Visible overflow can obscure adjacent controls even when nothing is clipped.
export function findHorizontalOverflow(slack) {
  return [...document.querySelectorAll("button, a[href], h1, h2, p")]
    .filter((el) => {
      const rect = el.getBoundingClientRect();
      return (
        rect.width > 1 &&
        rect.height > 1 &&
        el.clientWidth > 0 &&
        el.scrollWidth > el.clientWidth + slack
      );
    })
    .map(
      (el) =>
        `${el.tagName.toLowerCase()}.${el.className} overflows horizontally`,
    );
}

// Only authenticated maintenance pages may scroll on the reference touchscreen.
export function allowsPageScrolling(pathname) {
  return [
    "/dashboard/maintenance",
    "/dashboard/checks",
    "/dashboard/restart-confirm",
    "/dashboard/qlc-restart-confirm",
  ].includes(pathname);
}

// Horizontal content must fit the screen, including on scrollable pages.
// Rectangles also catch negative offsets and transforms that scrollWidth misses.
export function findOutsideScreenEdges(slack) {
  return [...document.querySelectorAll("body *")]
    .filter((el) => {
      if (el.closest("svg, [inert]") || !el.checkVisibility()) return false;
      const rect = el.getBoundingClientRect();
      return (
        rect.width > 1 &&
        rect.height > 1 &&
        (rect.left < -slack || rect.right > innerWidth + slack)
      );
    })
    .map((el) => {
      const rect = el.getBoundingClientRect();
      return `${el.tagName.toLowerCase()}.${el.className} spans ${rect.left}-${rect.right}, screen width is ${innerWidth}`;
    });
}

// Runs before any scrolling: regular pages must fit inside the visible screen,
// with the fixed status bar's actual height excluded from the content area.
export function findOutsideViewport(slack) {
  const shield = document.querySelector(".stagebox-wake-shield-page");
  if (shield?.checkVisibility()) {
    const rect = shield.getBoundingClientRect();
    return Math.abs(rect.left) <= slack &&
      Math.abs(rect.top) <= slack &&
      Math.abs(rect.right - innerWidth) <= slack &&
      Math.abs(rect.bottom - innerHeight) <= slack
      ? []
      : ["Wake shield does not cover the viewport"];
  }
  const main = document.querySelector(".stagebox-page");
  const bar = document.querySelector(".stagebox-status-bar");
  const persistentFooter = document.querySelector(".stagebox-footer");
  if (!main || !bar || !persistentFooter) return ["No dashboard content or footer found"];
  const problems = [];
  const footer = persistentFooter.getBoundingClientRect();
  if (footer.top < -slack || footer.bottom > innerHeight + slack)
    problems.push(
      `Status bar spans ${footer.top}-${footer.bottom}, screen height is ${innerHeight}`,
    );
  const bottom = Math.min(innerHeight, footer.top);
  if (scrollX || scrollY)
    problems.push(`Regular page is scrolled to ${scrollX},${scrollY}`);
  if (document.documentElement.scrollWidth > innerWidth + slack)
    problems.push(
      `Page width ${document.documentElement.scrollWidth} exceeds viewport width ${innerWidth}`,
    );
  if (document.documentElement.scrollHeight > innerHeight + slack)
    problems.push(
      `Page height ${document.documentElement.scrollHeight} exceeds viewport height ${innerHeight}`,
    );
  for (const el of [
    ...main.querySelectorAll("*"),
    ...document.querySelectorAll(".stagebox-navigation *"),
  ]) {
    if (
      el.closest("svg, [inert]") ||
      !el.checkVisibility({ visibilityProperty: true })
    )
      continue;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 1 || rect.height <= 1) continue;
    const availableBottom = el.closest(".stagebox-navigation")
      ? bar.getBoundingClientRect().top
      : bottom;
    if (
      rect.left < -slack ||
      rect.right > innerWidth + slack ||
      rect.top < -slack ||
      rect.bottom > availableBottom + slack
    )
      problems.push(
        `${el.tagName.toLowerCase()}.${el.className} ${el.textContent.trim().slice(0, 60)}: spans ${rect.left},${rect.top}-${rect.right},${rect.bottom}, available viewport is 0,0-${innerWidth},${availableBottom}`,
      );
  }
  return problems;
}

// Check every control, including disabled buttons. isVisible()
// alone accepts controls outside the viewport or covered by the fixed footer.
export function findUnreachableControls(slack) {
  const problems = [];
  const bar = document.querySelector(".stagebox-status-bar");
  const footer = document.querySelector(".stagebox-footer");
  for (const el of document.querySelectorAll(
    ".stagebox-page button, .stagebox-page a[href], .stagebox-navigation button",
  )) {
    if (el.closest("[inert]") || !el.checkVisibility()) continue;
    el.scrollIntoView({
      block: "center",
      inline: "nearest",
      behavior: "instant",
    });
    const rect = el.getBoundingClientRect();
    const bottom = Math.min(
      innerHeight,
      (el.closest(".stagebox-navigation") ? bar : footer)?.getBoundingClientRect().top ?? innerHeight,
    );
    if (
      rect.left < -slack ||
      rect.right > innerWidth + slack ||
      rect.top < -slack ||
      rect.bottom > bottom + slack
    ) {
      problems.push(
        `${el.textContent.trim()}: control spans ${rect.left},${rect.top}-${rect.right},${rect.bottom}, available screen is 0,0-${innerWidth},${bottom}`,
      );
    }
  }
  return problems;
}
