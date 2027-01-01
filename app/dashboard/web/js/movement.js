// Quiet movement. One rule: when somebody presses something, nothing on the page jumps.
// Most of it is in css/movement.css. Here is only what has to remember where things were before.
// With "reduce motion" switched on in the phone or computer nothing moves.

const EASE = 'cubic-bezier(0.2, 0.7, 0.2, 1)'; // starts at once, lands softly
const MOST_THINGS = 80; // a longer list changes at once

// When something in these is added, removed, shown or hidden, the rest slides to its new place.
const LISTS = '.page, .page-head, .tab-page, .stack, .row, .fields, .cards, .files, .list, .chips, .toasts';
// These get taller or shorter slowly, so that what is below them slides.
const BOXES = '.stack > section, .login > form, .option > span, .field, .connection > div, .editor fieldset, details > div';
// When these get shorter than they are scrolled, the browser moves them back at once. They slide back instead.
const SCROLLED = '.page, #commandForm, #scheduleForm';

const canMove = () => !document.hidden && !matchMedia('(prefers-reduced-motion: reduce)').matches;
const afterDrawing = (job) => requestAnimationFrame(() => setTimeout(job));
// Just before the page is drawn, when everything is in its place: a new observer reports at that moment.
const beforeDrawing = (job) => new ResizeObserver((_, observer) => { observer.disconnect(); job(); }).observe(document.documentElement);

let isChanging = false; // something has changed since the page was drawn last
let isHeld = false; // while the whole page changes at once, the things in it do not move by themselves
let foldEnd = 0; // a fold opens or closes by itself until then

// -- small movements ----------------------------------------------------------------------------

// Something new fades in and rises a little.
function comeIn(el, delay = 0) {
  if (!canMove()) return;
  el.animate([{ opacity: 0, translate: '0 8px' }, {}], { duration: 220, delay, easing: EASE, fill: 'backwards' });
}

// Scrolls until `el` is seen.
function bringIntoView(el, place) {
  el.scrollIntoView({ ...place, behavior: canMove() ? 'smooth' : 'auto' });
}

// Lets `el` slide to its place from `x`, `y` pixels beside it, or from where it is seen right now.
function slide(el, x, y) {
  const [nowX, nowY = 0] = (getComputedStyle(el).translate || '').split(' ').map((shift) => parseFloat(shift) || 0);
  el.animate([{ translate: `${x + nowX}px ${y + nowY}px` }, { translate: '0 0' }], { duration: 280, easing: EASE });
}

// A card is as high as its neighbour. When it gets another neighbour, its height changes, but not the height of the row.
function stretch(card, from, to) {
  const step = (height) => ({ height: `${height}px`, marginBottom: `${to - height}px` });
  card.animate([step(from), step(to)], { id: 'stretch', duration: 280, easing: EASE });
}

// What is gone from `list` fades out where it was. `gone` has a pair for each: the element and its place, see flow().
function fadeOut(list, gone) {
  const layer = list.cloneNode(false); // the same classes, so that everything in it still looks the same
  const { left, top } = list.getBoundingClientRect();
  layer.classList.add('leaving');
  layer.setAttribute('x-ignore', ''); // Alpine leaves it alone
  layer.inert = true;
  layer.style.cssText = `left: ${left - list.offsetLeft}px; top: ${top}px`;
  const seen = list.closest('.window > .content')?.getBoundingClientRect(); // in a window it does not cover the buttons below
  if (seen) layer.style.clipPath = `rect(${seen.top - top}px 200vw ${seen.bottom - top}px -200vw)`;
  for (const [el, [x, y, width, height]] of gone) {
    const copy = el.isConnected ? el.cloneNode(true) : el; // hidden things are still needed, removed ones are not
    Object.assign(copy.style, {
      display: '', position: 'absolute', margin: 0,
      left: `${x}px`, top: `${y}px`, width: `${width + 1}px`, height: `${height}px`, // 1 more: the browser has rounded it
    });
    layer.append(copy);
  }
  (list.closest('dialog, [popover]') || document.body).append(layer);
  layer.animate([{}, { opacity: 0 }], { duration: 170, fill: 'forwards' }).onfinish = () => layer.remove();
}

// Alpine takes a card apart before it removes it. This puts it together again, beginning with the last step.
function putTogether(changes) {
  for (const { target, addedNodes, removedNodes, nextSibling } of [...changes].reverse()) {
    if (target.isConnected) continue;
    addedNodes.forEach((node) => node.remove());
    removedNodes.forEach((node) => target.insertBefore(node, nextSibling?.parentNode === target ? nextSibling : null));
  }
}

// -- pages, boxes and lists: all is measured just before it is drawn ------------------------------

// Pages come first: how far does the browser move them? Then the boxes, which keep their old size for now.
// Then the lists, which see what is in another place. Every job is done when the size of something it watches changes.
const scrolled = [];
const jobs = new Map(); // each with what it watches

const sizes = new ResizeObserver((changes) => {
  scrolled.forEach(slideBack);
  for (const [job, watched] of jobs) if (changes.some(({ target }) => watched.has(target))) job();
});

function watch(job, elements) {
  if (!jobs.has(job)) jobs.set(job, new WeakSet());
  for (const el of elements) {
    jobs.get(job).add(el);
    sizes.observe(el);
  }
}

// `page` has kept its old height until now, so the browser could not move it. Now it gets its new one.
function slideBack(page) {
  if (!page.offsetWidth) return;
  const scroller = page.closest('.window > .content') || document.scrollingElement;
  const before = scroller.scrollTop;
  page.style.minHeight = '';
  page.style.overflow = 'clip'; // what is still on its way to its place does not make it longer
  const shift = scroller.scrollTop - before;
  page.style.overflow = '';
  page.style.minHeight = `${page.offsetHeight}px`;
  if (shift && isChanging && !isHeld && canMove() && !isTyping(page)) slide(page, 0, Math.max(shift, -innerHeight));
}

const isTyping = (box) => box.querySelector('textarea:is(:focus, :active)'); // nobody waits for a movement while typing

// When something inside already gets taller or shorter, `box` only follows.
const mustFollow = (box) => performance.now() < foldEnd || isTyping(box)
  || box.getAnimations({ subtree: true }).some(({ id, effect }) => id === 'grow' && effect.target !== box);

function grow(box) {
  let width = box.offsetWidth;
  let height = box.offsetHeight;
  let movement;

  const follow = () => {
    if (movement && mustFollow(box)) return; // it looks again at its end
    const oldWidth = width;
    const oldHeight = movement ? box.offsetHeight : height; // a second press goes on from where it is right now
    movement?.cancel();
    movement = null;
    width = box.offsetWidth;
    height = box.offsetHeight;
    if (!oldHeight || !height || width !== oldWidth || Math.abs(height - oldHeight) < 4) return;
    if (isHeld || !canMove() || mustFollow(box)) return;
    const step = (size) => ({ height: `${size}px`, overflow: 'visible clip', alignContent: 'start' });
    movement = box.animate([step(oldHeight), step(height)], { id: 'grow', duration: 240, easing: EASE });
    movement.onfinish = () => {
      movement = null;
      follow();
    };
  };
  watch(follow, box.children);
}

function flow(list) {
  let isShown = false;
  let places = new Map(); // of every visible thing, as it was drawn last: [left, top, width, height]
  let changes = []; // since then

  const look = () => {
    const before = places;
    const shown = [...list.children].filter((el) => el.offsetWidth && !el.classList.contains('leaving'));
    const start = list.offsetLeft; // a row at the far side of the page begins somewhere else when it gets shorter
    places = new Map(shown.map((el) => [el, [start + el.offsetLeft, el.offsetTop, el.offsetWidth, el.offsetHeight]]));
    isShown = list.offsetWidth > 0;
    watch(job, shown.filter((el) => !before.has(el)));
    for (const el of before.keys()) if (!places.has(el)) sizes.unobserve(el);
  };

  const move = () => {
    const [wasShown, before, done] = [isShown, places, changes];
    changes = [];
    list.getAnimations({ subtree: true }).forEach((movement) => movement.id === 'stretch' && movement.cancel()); // see stretch()
    look();
    if (!wasShown || !isShown || isHeld || !canMove() || Math.max(before.size, places.size) > MOST_THINGS) return;

    const gone = [...before].filter(([el]) => !places.has(el));
    if (gone.length) {
      putTogether(done);
      fadeOut(list, gone);
    }
    for (const [el, [left, top, , height]] of places) {
      if (!before.has(el)) {
        comeIn(el, before.size ? 50 : 0); // the others make room first
        continue;
      }
      const [oldLeft, oldTop, , oldHeight] = before.get(el);
      if (oldLeft !== left || oldTop !== top) slide(el, oldLeft - left, oldTop - top);
      if (oldHeight !== height && list.matches('.cards')) stretch(el, oldHeight, height);
    }
  };

  const job = () => (changes.length ? move() : look());
  watch(job, [list]);
  new MutationObserver((news) => {
    if (!changes.length && !news.some(({ type, target }) => (type === 'childList' ? target : target.parentElement) === list)) return;
    changes.push(...news);
    sizes.unobserve(list); // observed again, it is reported just before the page is drawn: after all the steps Alpine takes
    sizes.observe(list);
  }).observe(list, { childList: true, subtree: true, attributes: true, attributeFilter: ['style'] });
}

// While the browser fades between two pictures of the page, a press only reaches the picture.
// Then the fade ends at once, and what is below the pointer gets the press.
function passPressesOn(fade) {
  const press = () => {
    fade.skipTransition();
    addEventListener('click', ({ target, clientX, clientY }) => {
      if (target !== document.documentElement) return;
      document.elementFromPoint(clientX, clientY)?.closest('button, a, label, summary')?.click();
    }, { once: true });
  };
  addEventListener('pointerdown', press, { once: true });
  fade.finished.finally(() => removeEventListener('pointerdown', press));
}

// -- for the other files ------------------------------------------------------------------------

DashboardParts.movement = {
  startMovement() {
    if (!document.getAnimations) return; // browsers from before 2021 change everything at once
    this._watchChanges();
    scrolled.push(...document.querySelectorAll(SCROLLED));
    scrolled.forEach((page) => [...page.children].forEach((part) => sizes.observe(part)));
    [...document.querySelectorAll(BOXES)].reverse().forEach(grow); // the inner ones first: they move, and the outer ones follow
    document.querySelectorAll(LISTS).forEach(flow);
  },

  _watchChanges() {
    new MutationObserver((changes) => {
      if (changes.every(({ target }) => scrolled.includes(target))) return; // that was slideBack()
      if (changes.some(({ target, attributeName }) => attributeName === 'open' && target.matches('details'))) foldEnd = performance.now() + 300;
      isChanging = true;
      afterDrawing(() => { isChanging = false; });
    }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['open', 'style'] });
  },

  // Opens another page with `change`. The old one fades out exactly where it was, although the page is back at its top.
  turnPage(change) {
    const { head, pages } = this.$refs;
    const before = pages.getBoundingClientRect().top;
    const isScrolled = window.scrollY > 0;
    if (isScrolled) this._holdStill();
    change();
    comeIn(isScrolled ? head : head.firstElementChild); // the search field stays, but only when it could be seen before
    beforeDrawing(() => pages.style.setProperty('--moved', `${before - pages.getBoundingClientRect().top}px`));
  },

  _holdStill() {
    isHeld = true;
    afterDrawing(() => { isHeld = false; });
  },

  // Other colours, another language, logging in: the browser fades from a picture of the old page to the new one.
  smoothly(change) {
    if (!document.startViewTransition || !canMove()) return void change();
    const fade = document.startViewTransition(async () => {
      this._holdStill();
      change();
      await this.$nextTick();
    });
    fade.ready.catch(() => {}); // a second press skips the first fade
    passPressesOn(fade);
  },
};
