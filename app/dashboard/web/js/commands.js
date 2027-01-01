// Custom commands: the list, the search, and the window to add, change or copy one.

const SHORTEST_PHONE = 7; // digits, with the country code
const MAX_COUNTDOWN_DATES = 100;
let nextDateKey = 1; // stable key for Alpine x-for so movement.js slides the right date
const emptyCountdownDate = () => ({ _key: nextDateKey++, title: '', start: '', time: '00:00', end: '', yearly: false });

// Phone numbers separated by commas, semicolons or new lines, as a list. Only digits and "+" are kept.
const readNumbers = (text) =>
  (text || '').split(/[\r\n,;،]+/).map((number) => number.replace(/[^\d+]/g, '')).filter(Boolean);

// What a command can answer with, and the icon for it.
const COMMAND_TYPES = [
  { key: 'text', icon: 'lines' },
  { key: 'sticker', icon: 'sticker', hasFile: true },
  { key: 'image', icon: 'image', hasFile: true },
  { key: 'document', icon: 'file', hasFile: true },
  { key: 'countdown', icon: 'clock' },
  { key: 'copy_command', icon: 'echo' },
];

DashboardParts.commands = {
  async fetchCommands(mustWork = false) {
    await this.load('/api/commands', (list) => { this.commands = list || []; }, mustWork);
  },

  get filteredCommands() {
    const type = this.commandTypeFilter;
    return this.commands.filter(
      (cmd) => (type === 'all' || cmd.response_type === type)
        && this.isFound('commands', [cmd.triggers, cmd.response_text, cmd.media_name])
    );
  },

  get visibleCommands() {
    return this.filteredCommands.slice(0, this.commandsLimit);
  },

  // -- the card of a command ------------------------------------------------------------------

  wordsOf(cmd) {
    return [...new Set((cmd.triggers || '').split(/[,،]/).map((word) => word.trim()).filter(Boolean))];
  },

  iconOfType(type) {
    return COMMAND_TYPES.find((known) => known.key === type)?.icon || 'chat';
  },

  commandAnswer(cmd) {
    if (cmd.response_type === 'copy_command') return this.formatCopyCommandPreview(cmd.response_text);
    if (cmd.response_type === 'countdown') return this.formatCountdownPreview(cmd.response_text);
    return cmd.response_text || cmd.media_name || '—';
  },

  // -- the window: what is in it --------------------------------------------------------------

  _emptyCommandForm() {
    return {
      id: null,
      triggers: '',
      match_type: 'exact',
      response_type: 'text',
      response_text: '',
      media_id: null,
      is_active: 1,
      reply_to_message: 1,
      admin_only: 0,
      target_quoted: 0,
      require_bot_mention: 0,
      specificNumbersOnly: false,
      allowed_numbers_list: [],
      countdown_mode: 'specific',
      countdown_date: '',
      countdown_yearly: false,
      countdown_once_before: COUNTDOWN_TEXTS.onceBefore,
      countdown_once_after: COUNTDOWN_TEXTS.onceAfter,
      countdown_day_of_month: 27,
      countdown_day_of_week: 'friday',
      countdown_time: '00:00',
      countdown_title: '',
      copy_position: 'middle',
      copy_prefix: '',
      copy_suffix: '',
      copy_space: true,
      copy_wrap: 'none',
      countdown_dates: [emptyCountdownDate()],
      countdown_before: COUNTDOWN_TEXTS.before,
      countdown_during: COUNTDOWN_TEXTS.during,
      countdown_after: COUNTDOWN_TEXTS.after,
    };
  },

  _formOf(cmd) {
    const form = this._emptyCommandForm();
    for (const name of Object.keys(form)) form[name] = cmd[name] ?? form[name];
    form.allowed_numbers_list = readNumbers(cmd.allowed_numbers);
    form.specificNumbersOnly = form.allowed_numbers_list.length > 0;
    if (form.target_quoted) form.reply_to_message = 0;
    if (form.match_type === 'bot_mention') form.require_bot_mention = 0; // so it is off when the match type changes

    if (cmd.response_type === 'countdown') {
      const saved = this.readCountdown(cmd.response_text);
      form.countdown_day_of_month = saved.day_of_month ?? form.countdown_day_of_month;
      form.countdown_day_of_week = saved.day_of_week || form.countdown_day_of_week;
      form.countdown_time = saved.time || form.countdown_time;
      form.countdown_title = saved.title || '';
      if (saved.periods) Object.assign(form, this._readCountdownDates(saved));
      else if (['daily', 'weekly', 'monthly'].includes(saved.mode)) form.countdown_mode = saved.mode;
      else Object.assign(form, this._readCountdownOnce(saved));
    }
    if (cmd.response_type === 'copy_command') {
      const saved = this.readJson(cmd.response_text) || { prefix: cmd.response_text };
      form.copy_position = saved.position || form.copy_position;
      form.copy_prefix = saved.prefix || '';
      form.copy_suffix = saved.suffix || '';
      form.copy_space = saved.use_space ?? form.copy_space;
      form.copy_wrap = saved.wrap_style || form.copy_wrap;
    }
    return form;
  },

  // The day, time and texts of a countdown to one time. An older one can have its text in "template".
  _readCountdownOnce(saved) {
    const [, date = '', time = '00:00'] = /^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}))?/.exec(saved.target_datetime || saved.date || '') || [];
    const older = /\{(days|hours|minutes|seconds)\}/.test(saved.template || '') && saved.template;
    return {
      countdown_mode: 'specific',
      countdown_date: date,
      countdown_yearly: !!saved.yearly,
      countdown_time: time,
      countdown_once_before: saved.before || older || COUNTDOWN_TEXTS.onceBefore,
      countdown_once_after: saved.after || COUNTDOWN_TEXTS.onceAfter,
    };
  },

  // The days and texts of a countdown to day zones, like holidays.
  _readCountdownDates(saved) {
    const dates = Array.isArray(saved.periods) ? saved.periods : [];
    return {
      countdown_mode: 'dates',
      countdown_dates: dates.length
        ? dates.map((date) => ({
            _key: nextDateKey++,
            title: String(date?.title || ''),
            start: String(date?.start || ''),
            time: String(date?.time || '00:00'),
            end: String(date?.end || ''),
            yearly: !!date?.yearly,
          }))
        : [emptyCountdownDate()],
      countdown_before: saved.before || COUNTDOWN_TEXTS.before,
      countdown_during: saved.during || COUNTDOWN_TEXTS.during,
      countdown_after: saved.after || COUNTDOWN_TEXTS.after,
    };
  },

  // The answer the way it is saved: a countdown and a "copy command" are saved as JSON.
  _answerToSave() {
    const form = this.commandForm;
    if (form.response_type === 'countdown' && form.countdown_mode === 'specific') {
      const [before, after] = [form.countdown_once_before.trim(), form.countdown_once_after.trim()];
      return JSON.stringify({
        mode: 'specific',
        target_datetime: `${form.countdown_date}T${form.countdown_time || '00:00'}`,
        title: form.countdown_title.trim(),
        ...(form.countdown_yearly && { yearly: true }),
        ...(before !== COUNTDOWN_TEXTS.onceBefore && { before }), // the usual texts are not saved, the bot knows them
        ...(after !== COUNTDOWN_TEXTS.onceAfter && { after }),
      });
    }
    if (form.response_type === 'countdown' && form.countdown_mode === 'dates') {
      const texts = { before: form.countdown_before.trim(), during: form.countdown_during.trim(), after: form.countdown_after.trim() };
      const changed = Object.entries(texts).filter(([name, text]) => text && text !== COUNTDOWN_TEXTS[name]);
      return JSON.stringify({
        mode: 'dates',
        version: 2, // a page from before January 2027 saves no version, see forget_old_texts in countdown_dates.py
        periods: form.countdown_dates.map(({ title, start, time, end, yearly }) => ({
          title: title.trim(),
          start: start.trim(),
          time: time || '00:00',
          end: end.trim(),
          yearly: !!yearly,
        })),
        ...Object.fromEntries(changed), // the usual texts are not saved, the bot knows them
      });
    }
    if (form.response_type === 'countdown') {
      return JSON.stringify({
        mode: form.countdown_mode,
        day_of_month: Math.min(31, Math.max(1, parseInt(form.countdown_day_of_month, 10) || 1)),
        day_of_week: form.countdown_day_of_week,
        time: form.countdown_time || '00:00',
        title: form.countdown_title.trim(),
      });
    }
    if (form.response_type === 'copy_command') {
      return JSON.stringify({
        position: form.copy_position,
        prefix: form.copy_prefix,
        suffix: form.copy_suffix,
        use_space: !!form.copy_space,
        wrap_style: form.copy_wrap,
      });
    }
    return form.response_type === 'sticker' ? '' : form.response_text; // WhatsApp shows no text below a sticker
  },

  // -- the window: what it shows ----------------------------------------------------------------

  get needsFile() {
    return !!COMMAND_TYPES.find((type) => type.key === this.commandForm.response_type)?.hasFile;
  },

  get needsMention() {
    return !!this.commandForm.require_bot_mention || this.commandForm.match_type === 'bot_mention';
  },

  get needsNumbers() {
    return this.commandForm.specificNumbersOnly || this.commandForm.match_type === 'every_message';
  },

  get chosenFile() {
    return this.mediaList.find((file) => file.id === Number(this.commandForm.media_id));
  },

  // A sticker needs a picture; everything can be sent as a document. The chosen file is always in the list.
  get pickableFiles() {
    const fits = {
      sticker: this.isPicture,
      image: (file) => this.isPicture(file) || file.mimetype?.startsWith('video/'),
    }[this.commandForm.response_type] || (() => true);
    return this.mediaList.filter((file) => fits(file) || file === this.chosenFile);
  },

  // Words that another command has, too. That is allowed, but only one of the two answers.
  get sameWords() {
    const plain = (word) => this.plainText(word.replace(/^[-–—ـ]+/, ''));
    const others = [
      ...this.botMessages.commands.map((cmd) => ({ name: this.getCommandName(cmd), words: cmd.triggers })),
      ...this.commands
        .filter((cmd) => cmd.id !== this.commandForm.id)
        .map((cmd) => ({ name: this.commandAnswer(cmd).slice(0, 40), words: this.wordsOf(cmd) })),
    ];
    return this.wordsOf(this.commandForm).flatMap((word) => {
      const other = others.find(({ words }) => words.some((used) => plain(used) === plain(word)));
      return other ? [this.t('wordAlsoIn', { word, name: other.name })] : [];
    });
  },

  // The message of the other person in the preview.
  get previewQuestion() {
    const { match_type: match, triggers } = this.commandForm;
    if (match === 'every_message') return this.t('previewAnyMessage');
    const word = triggers.split(/[,،]/)[0].trim() || '…';
    return { contains: `… ${word} …`, startswith: `${word} …`, bot_mention: `@bot ${word}` }[match] || word;
  },

  async uploadForCommand(event) {
    const file = await this.uploadFile(event.target.files[0]);
    event.target.value = '';
    if (!file) return;
    this.commandForm.media_id = file.id;
    delete this.commandErrors.media_id;
  },

  // -- the window: open and close ---------------------------------------------------------------

  _openCommandModal(form, isEditing) {
    this.isEditing = isEditing;
    this.newAllowedNumberInput = '';
    this.commandErrors = {};
    this.commandForm = form;
    this.commandFormSnapshot = JSON.stringify(form);
    this.showCommandModal = true;
    if (!this.tabState.media.loaded) this.fetchMedia(); // the files to choose from
    if (!this.botMessages.commands.length) this.fetchBotMessages(); // for "sameWords"
  },

  openCreateCommandModal() {
    this._openCommandModal(this._emptyCommandForm(), false);
  },

  openEditCommandModal(cmd) {
    this._openCommandModal(this._formOf(cmd), true);
  },

  duplicateCommand(cmd) {
    this._openCommandModal({ ...this._formOf(cmd), id: null, triggers: '' }, false); // two commands cannot have the same words
  },

  async requestCloseCommandModal() {
    if (this.isBusy('command')) return;
    const isChanged = JSON.stringify(this.commandForm) !== this.commandFormSnapshot || this.newAllowedNumberInput.trim();
    if (isChanged) {
      const discard = await this.askConfirm({
        title: this.t('unsaved'),
        message: this.t('confirmDiscard'),
        confirmLabel: this.t('discard'),
        danger: true,
      });
      if (!discard) return;
    }
    this.showCommandModal = false;
  },

  // -- the window: switches and phone numbers -------------------------------------------------

  // "Reply to the message" and "reply to the quoted message" cannot both be on.
  toggleSelfReplySwitch() {
    this.commandForm.reply_to_message = this.commandForm.reply_to_message ? 0 : 1;
    if (this.commandForm.reply_to_message) this.commandForm.target_quoted = 0;
  },

  toggleTargetReplySwitch() {
    this.commandForm.target_quoted = this.commandForm.target_quoted ? 0 : 1;
    if (this.commandForm.target_quoted) this.commandForm.reply_to_message = 0;
  },

  toggleSpecificNumbers() {
    this.commandForm.specificNumbersOnly = !this.commandForm.specificNumbersOnly;
    if (!this.commandForm.specificNumbersOnly) this.commandForm.allowed_numbers_list = [];
    delete this.commandErrors.allowed_numbers;
  },

  // A number with a missing part stays in the field, with a hint.
  addAllowedNumber() {
    const numbers = readNumbers(this.newAllowedNumberInput);
    const isTooShort = (number) => number.replace(/\D/g, '').length < SHORTEST_PHONE;
    const added = numbers.filter((number) => !isTooShort(number));
    this.commandForm.allowed_numbers_list = [...new Set([...this.commandForm.allowed_numbers_list, ...added])];
    this.newAllowedNumberInput = numbers.filter(isTooShort).join(', ');
    delete this.commandErrors.allowed_numbers;
    if (this.newAllowedNumberInput) this.commandErrors.allowed_numbers = this.t('errNumberShort');
  },

  removeAllowedNumber(idx) {
    this.commandForm.allowed_numbers_list.splice(idx, 1);
  },

  addCountdownDate() {
    if (this.commandForm.countdown_dates.length >= MAX_COUNTDOWN_DATES) {
      this.commandErrors.dates = this.t('errDatesTooMany');
      return;
    }
    this.commandForm.countdown_dates.push(emptyCountdownDate());
    delete this.commandErrors.dates;
  },

  removeCountdownDate(idx) {
    const [removed] = this.commandForm.countdown_dates.splice(idx, 1);
    if (removed) delete this.commandErrors[`date_${removed._key}`];
  },

  syncLastDay(date) {
    if (date.start && (!date.end || date.end < date.start)) date.end = date.start;
    delete this.commandErrors[`date_${date._key}`];
  },

  // The first two numbers, and how many more there are.
  formatAllowedNumbersBadge(saved) {
    const numbers = readNumbers(saved);
    const more = numbers.length > 2 ? ` (+${numbers.length - 2})` : '';
    return numbers.slice(0, 2).join(', ') + more;
  },

  // -- save, switch, delete -------------------------------------------------------------------

  _findCommandErrors() {
    const form = this.commandForm;
    const errors = {};
    if (form.match_type !== 'every_message' && !form.triggers.trim()) {
      errors.triggers = this.t('errWordsMissing');
    }
    if (this.needsNumbers && this.newAllowedNumberInput) errors.allowed_numbers = this.t('errNumberShort');
    else if (this.needsNumbers && !form.allowed_numbers_list.length) errors.allowed_numbers = this.t('errNumbersMissing');
    if (form.response_type === 'text' && !form.response_text.trim()) {
      errors.response_text = this.t('errAnswerMissing');
    }
    if (form.response_type === 'countdown' && form.countdown_mode === 'specific' && !form.countdown_date) {
      errors.countdown_date = this.t('errDayMissing');
    }
    if (form.response_type === 'countdown' && form.countdown_mode === 'dates') {
      if (!form.countdown_dates.length) errors.dates = this.t('errDatesEmpty');
      else if (form.countdown_dates.length > MAX_COUNTDOWN_DATES) errors.dates = this.t('errDatesTooMany');
      for (const date of form.countdown_dates) {
        const key = `date_${date._key}`;
        if (!date.start || !date.end) errors[key] = this.t('errDatesMissing');
        else if (date.end < date.start) errors[key] = this.t('errLastDayFirst');
      }
    }
    if (this.needsFile && !Number(form.media_id)) errors.media_id = this.t('errFileMissing');
    return errors;
  },

  async saveCommand() {
    const form = this.commandForm;
    if (this.needsNumbers) this.addAllowedNumber(); // a number that was typed but not added yet
    this.commandErrors = this._findCommandErrors();
    if (Object.keys(this.commandErrors).length) {
      await this.$nextTick();
      const error = document.querySelector('#commandForm .error:not([style*="none"])');
      if (error) bringIntoView(error, { block: 'center' });
      return;
    }

    await this.work('command', this.t('errSave'), async () => {
      const body = {
        triggers: form.match_type === 'every_message' ? '' : form.triggers,
        match_type: form.match_type,
        response_type: form.response_type,
        response_text: this._answerToSave(),
        media_id: this.needsFile ? Number(form.media_id) : 0, // 0 = no file
        is_active: form.is_active ? 1 : 0,
        reply_to_message: form.reply_to_message && !form.target_quoted ? 1 : 0,
        admin_only: form.admin_only ? 1 : 0,
        target_quoted: form.target_quoted ? 1 : 0,
        require_bot_mention: form.require_bot_mention || form.match_type === 'bot_mention' ? 1 : 0,
        allowed_numbers: this.needsNumbers ? form.allowed_numbers_list.join(', ') : '',
      };
      if (this.isEditing) await this.api(`/api/commands/${form.id}`, { method: 'PUT', body });
      else await this.api('/api/commands', { method: 'POST', body });
      this.addToast(this.t('saved'));
      this.showCommandModal = false;
      await this.fetchCommands();
    });
  },

  async toggleCommand(id) {
    const cmd = this.commands.find((c) => c.id === id);
    const before = cmd.is_active;
    await this.work(`command${id}`, this.t('errSave'), async () => {
      cmd.is_active = before ? 0 : 1; // shown at once, and taken back when the server says no
      try {
        cmd.is_active = (await this.api(`/api/commands/${id}/toggle`, { method: 'PATCH' })).is_active;
      } catch (e) {
        cmd.is_active = before;
        throw e;
      }
    });
  },

  async deleteCommand(id) {
    const words = this.wordsOf(this.commands.find((cmd) => cmd.id === id)).join(', ') || this.t('match_every_message');
    if (!(await this.confirmDanger(this.t('delete'), this.t('confirmDeleteCommand', { words })))) return;
    await this.work(`command${id}`, this.t('errDelete'), async () => {
      await this.api(`/api/commands/${id}`, { method: 'DELETE' });
      this.commands = this.commands.filter((cmd) => cmd.id !== id);
      this.addToast(this.t('deleted'));
    });
  },
};
