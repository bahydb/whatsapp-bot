// Things every page uses: texts in two languages, asking the server, "are you sure?", search, copy, previews.
const DashboardParts = {}; // every file of this folder adds its functions here, and app.js puts them together

// The signs a "copy command" can put around the text, by the name they are saved under.
const WRAPS = { parentheses: '()', brackets: '[]', curly: '{}', quotes: '""' };

// The usual texts of a countdown to day zones, and to one time (same as features/custom_commands/countdown_dates.py and countdown.py).
const COUNTDOWN_TEXTS = {
  before: '{title}\nباقي {days} يوم و{hours} ساعة و{minutes} دقيقة و{seconds} ثانية\nمدتها : {total} يوم',
  during: '{title}\nالموعد جارٍ الآن، اليوم {day} من {total}\nبقي : {days} يوم و{hours} ساعة و{minutes} دقيقة و{seconds} ثانية',
  after: 'لا توجد مواعيد قادمة حالياً.',
  onceBefore: '{title}\n{days} يوم و{hours} ساعة و{minutes} دقيقة و{seconds} ثانية',
  onceAfter: "🎉 حان موعد '{title}' أو انتهى وقت العد التنازلي!",
};

// How a word is said with 2, with 3 to 10, and with every other number (same as features/custom_commands/counting.py).
const ARABIC_UNITS = [
  ['يومان', 'أيام', 'يوم'],
  ['ساعتان', 'ساعات', 'ساعة'],
  ['دقيقتان', 'دقائق', 'دقيقة'],
  ['ثانيتان', 'ثوانٍ', 'ثانية'],
];

// Fills the {placeholders} of a countdown for its preview: "{hours} ساعة" with 5 becomes "5 ساعات".
const fillCountdown = (template, values) =>
  template.replace(/\{([a-z]+)\}(?:([ \t]*)([\u0621-\u0652]+))?/g, (all, name, space = '', word = '') => {
    if (!(name in values)) return all;
    const number = Number(values[name]);
    const isCount = ['days', 'day', 'hours', 'minutes', 'seconds', 'total'].includes(name);
    const unit = isCount && ARABIC_UNITS.find((forms) => forms.includes(word));
    if (unit && (number === 1 || number === 2)) return unit[number === 2 ? 0 : 2]; // one day is only "يوم"
    const isFew = number % 100 >= 3 && number % 100 <= 10;
    return values[name] + space + (unit ? unit[isFew ? 1 : 2] : word);
  });

DashboardParts.helpers = {
  // -- texts ------------------------------------------------------------------------------------

  // The text for `key` in the chosen language: t('showMore', { shown: 60, total: 90 }) fills in the numbers.
  t(key, values = {}) {
    let text = TEXTS[key]?.[this.lang === 'ar' ? 1 : 0] || key;
    for (const [name, value] of Object.entries(values)) text = text.replaceAll(`{${name}}`, String(value));
    return text;
  },

  // The name, badge and description of a built-in command or text come from the server in both languages.
  _inLanguage(item, field) {
    return (this.lang === 'en' && item[`${field}_en`]) || item[field];
  },

  getCommandName(cmd) {
    return this._inLanguage(cmd, 'name');
  },

  getCommandBadge(cmd) {
    return this._inLanguage(cmd, 'permission_badge');
  },

  getCommandDesc(cmd) {
    return this._inLanguage(cmd, 'description');
  },

  // "2026-12-24 09:25" the way people write a date. Dates from the database are in UTC (`isUtc`), others stay as they are.
  niceDate(saved, isUtc = false) {
    const text = (saved || '').trim().replace(' ', 'T');
    const date = new Date(isUtc && !text.endsWith('Z') ? `${text}Z` : text);
    if (Number.isNaN(date.getTime())) return saved || '';
    const language = this.lang === 'ar' ? 'ar-u-ca-gregory-nu-latn' : 'en-GB';
    return date.toLocaleString(language, { dateStyle: 'medium', timeStyle: 'short' });
  },

  // "2027-03-09" the way people write a calendar day.
  niceDay(saved) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec((saved || '').trim());
    if (!match) return saved || '';
    const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
    if (Number.isNaN(date.getTime())) return saved || '';
    const language = this.lang === 'ar' ? 'ar-u-ca-gregory-nu-latn' : 'en-GB';
    return date.toLocaleDateString(language, { dateStyle: 'medium' });
  },

  // -- the server -------------------------------------------------------------------------------

  // Asks the server and returns its answer. When it refuses, the reason becomes the message of the error.
  async api(url, { method = 'GET', body, ignore401 = false } = {}) {
    const isFile = body instanceof FormData; // the browser describes a file by itself
    const options = { method, body: isFile ? body : JSON.stringify(body) };
    if (body !== undefined && !isFile) options.headers = { 'Content-Type': 'application/json' };

    let answer;
    try {
      answer = await fetch(url, options);
    } catch (e) {
      throw Object.assign(new Error(this.t('errNoConnection')), { isNetwork: true });
    }
    if (answer.status === 401 && !ignore401) {
      this.handleUnauthorized();
      throw Object.assign(new Error(this.t('sessionExpired')), { isAuth: true });
    }
    const data = await answer.json().catch(() => null);
    if (method !== 'GET') this.changesMade += 1;
    if (answer.ok) return data;
    const reason = data?.detail || data?.message || data?.error;
    const isList = Array.isArray(reason); // a value the server cannot read: one entry for each problem
    const text = isList ? reason.map((problem) => problem.msg).join(' ') : reason || this.t('errRequestFailed');
    throw Object.assign(new Error(text), { status: answer.status });
  },

  // Reads something and hands it to `show`. When that fails, the page keeps what it has, unless it `mustWork`.
  async load(url, show, mustWork = false) {
    try {
      let data;
      let before;
      do {
        before = this.changesMade;
        data = await this.api(url);
      } while (before !== this.changesMade); // something was saved in the meantime: this answer may be too old
      show(data);
    } catch (e) {
      if (mustWork) throw e;
    }
  },

  // Does the work behind a button. While it runs, isBusy(name) is true and a second click does nothing.
  // When it fails, the reason is shown.
  async work(name, failText, job) {
    if (this.busy[name]) return;
    this.busy[name] = true;
    try {
      await job();
    } catch (e) {
      if (!e.isAuth) this.addToast(e.message || failText, 'error');
    } finally {
      delete this.busy[name];
    }
  },

  isBusy(name) {
    return !!this.busy[name];
  },

  handleUnauthorized() {
    this._leave();
    this.loginError = this.t('sessionExpired');
  },

  // Returns the saved JSON object, or null when the text is something else.
  readJson(text) {
    try {
      const data = JSON.parse(text);
      return data && typeof data === 'object' ? data : null;
    } catch (e) {
      return null;
    }
  },

  // -- windows, search, copy --------------------------------------------------------------------

  // Opens or closes a <dialog>. The browser keeps the keyboard inside it, and Escape closes the one on top.
  // The browser reports a closed window a moment later. When it is open again by then, the report is too old:
  // that is why the windows have @close="$el.open || …".
  // Dialogs with tabindex="-1" take focus themselves so opening a window does not highlight the close button.
  setOpen(dialog, open) {
    if (open && !dialog.open) {
      dialog.showModal();
      if (dialog.hasAttribute('tabindex')) dialog.focus({ preventScroll: true });
    }
    if (!open && dialog.open) dialog.close();
  },

  // On a phone the tabs do not all fit next to each other: this pushes the row until the open one is seen.
  keepInView(tab, isOpen) {
    if (isOpen) this.$nextTick(() => bringIntoView(tab, { block: 'nearest', inline: 'center' }));
  },

  // Opens the "are you sure?" window and waits for the answer: true or false.
  askConfirm({ title, message, confirmLabel, danger = false }) {
    return new Promise((resolve) => {
      this.confirmModal = { open: true, title, message, confirmLabel, danger, _resolve: resolve };
    });
  },

  confirmDanger(title, message) {
    return this.askConfirm({ title, message, confirmLabel: title, danger: true });
  },

  resolveConfirm(answer) {
    const { open, _resolve: resolve } = this.confirmModal;
    this.confirmModal = { ...this.confirmModal, open: false, _resolve: null };
    if (open) resolve(answer);
  },

  // Searches only after the typing has stopped for a moment.
  searchSoon() {
    clearTimeout(this._searchTimer);
    this._searchTimer = setTimeout(() => {
      this.searchQueries = { ...this.searchTexts };
      this.commandsLimit = this.mediaLimit = 60;
    }, 150);
  },

  // "أهلاً" and "اهلا" are the same word: no vowel signs, and only one form of alef, ya and ta marbuta.
  plainText(text) {
    return (text || '').toLowerCase()
      .replace(/[\u0640\u064B-\u0652\u0670]/g, '')
      .replace(/[أإآٱ]/g, 'ا').replace(/ى/g, 'ي').replace(/ة/g, 'ه').trim();
  },

  // Does one of these texts contain what was typed into the search field of this page?
  isFound(page, texts) {
    const wanted = this.plainText(this.searchQueries[page]);
    return texts.some((text) => this.plainText(text).includes(wanted));
  },

  async copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) { // without https the browser has no clipboard for us: copy the old way
      const box = document.createElement('textarea');
      box.value = text;
      document.body.append(box);
      box.select();
      document.execCommand('copy');
      box.remove();
    }
    this.addToast(this.t('copied'));
  },

  copyFileLink(url) {
    this.copyText(window.location.origin + url);
  },

  // -- what a custom command will answer ----------------------------------------------------------

  // The bot does the same in features/custom_commands/answers.py.
  formatCopyCommandPreview(saved, typed = 'aaaa') {
    const config = this.readJson(saved);
    if (!config) return (saved || '-').replace(/\{command\}|\{input\}/g, typed);
    const [left = '', right = ''] = WRAPS[config.wrap_style] || '';
    const before = config.position === 'start' ? '' : config.prefix;
    const after = config.position === 'end' ? '' : config.suffix;
    return [before, left + typed + right, after].filter(Boolean).join(config.use_space === false ? '' : ' ');
  },

  // A countdown is saved as JSON, a very old one as "date | title".
  readCountdown(saved) {
    const [date, title = ''] = (saved || '').split('|');
    return this.readJson(saved) || { target_datetime: date.trim(), title: title.trim() };
  },

  // The title of a countdown and its date, for the card of the command.
  formatCountdownPreview(saved) {
    const { mode, title, time, target_datetime: date, day_of_month: day = 1, day_of_week: weekday, periods, yearly } = this.readCountdown(saved);
    if (periods) return this.formatDatesPreview(periods);
    let when = this.niceDate(date);
    if (yearly) when = `${when}, ${this.t('everyYear')}`;
    if (mode === 'daily') when = `${this.t('everyDay')}, ${time}`;
    if (mode === 'monthly') when = `${this.t('everyMonth', { day })}, ${time}`;
    if (mode === 'weekly') when = `${this.t('everyWeek', { day: this.t(`day_${weekday}`) })}, ${time}`;
    return [title, when].filter(Boolean).join('\n');
  },

  // The first three dates of a countdown, for the card of the command.
  formatDatesPreview(periods) {
    if (!Array.isArray(periods) || !periods.length) return '—';
    const lines = periods.slice(0, 3).map((period) => {
      const time = period?.time && period.time !== '00:00' ? `, ${period.time}` : '';
      const start = period?.start ? this.niceDay(period.start) + time : '';
      const end = this.niceDay(period?.end);
      const range = !start ? '' : (!end || period.start === period.end ? start : `${start} – ${end}`);
      const dates = range ? `\u2068${range}\u2069` : '';
      return [period?.title?.trim(), dates].filter(Boolean).join(' · ') || '—';
    });
    if (periods.length > 3) lines.push(this.t('moreDates', { count: periods.length - 3 }));
    return lines.join('\n');
  },

  // The chat bubble in the window of a command.
  getCommandBubblePreview() {
    const form = this.commandForm;
    if (form.response_type === 'copy_command') {
      const firstTrigger = form.triggers.split(/[,،]/)[0].trim();
      return this.formatCopyCommandPreview(this._answerToSave(), firstTrigger || 'aaaa');
    }
    if (form.response_type === 'countdown') {
      const isDates = form.countdown_mode === 'dates';
      const first = isDates ? form.countdown_dates[0] || {} : { title: form.countdown_title };
      let template = COUNTDOWN_TEXTS.onceBefore; // the bot always counts in Arabic
      if (form.countdown_mode === 'daily') template = template.replace('{days} يوم و', ''); // never a whole day
      if (isDates) template = form.countdown_before.trim() || COUNTDOWN_TEXTS.before;
      if (form.countdown_mode === 'specific') template = form.countdown_once_before.trim() || template;
      template = template.split(/\r?\n\s*---\s*(?:\r?\n|$)/)[0].trim();
      const startMs = Date.parse(`${first.start}T00:00:00Z`);
      const endMs = Date.parse(`${first.end}T00:00:00Z`);
      const total = !Number.isNaN(startMs) && !Number.isNaN(endMs) && endMs >= startMs
        ? Math.round((endMs - startMs) / 86400000) + 1
        : 5;
      const values = {
        title: (first.title || '').trim(),
        ...(isDates && { start: first.start || '2027-03-09', end: first.end || '2027-03-13', total: String(total), day: '1' }),
        days: form.countdown_mode === 'weekly' ? '4' : '12',
        hours: '5',
        minutes: '30',
        seconds: '10',
      };
      return fillCountdown(template, values).trim() || '…';
    }
    const text = this._answerToSave().split(/\n---\n/)[0].trim(); // several answers: the first one
    if (form.response_type === 'text') return text || '…';
    if (!this.chosenFile) return `[${this.t('noFileChosen')}]\n${text}`.trim();
    return [!this.isPicture(this.chosenFile) && `[${this.chosenFile.original_name}]`, text].filter(Boolean).join('\n');
  },
};
