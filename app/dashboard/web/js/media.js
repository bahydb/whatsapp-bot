// The media library: list, upload, delete, and how much space is used.

const FILE_ENDINGS = '.webp,.jpg,.jpeg,.png,.gif,.pdf,.mp4';

DashboardParts.media = {
  async fetchMedia(mustWork = false) {
    await this.load('/api/media', (list) => { this.mediaList = list || []; }, mustWork);
  },

  async fetchStorage(mustWork = false) {
    await this.load('/api/media/storage/analytics', (info) => { this.storageInfo = info || {}; }, mustWork);
  },

  // The list itself is only loaded on the pages that show it; the number comes with the storage info.
  get mediaCount() {
    return this.storageInfo.total_media_files ?? this.mediaList.length;
  },

  get filteredMedia() {
    return this.mediaList.filter((file) => this.isFound('media', [file.original_name]));
  },

  get visibleMedia() {
    return this.filteredMedia.slice(0, this.mediaLimit);
  },

  isPicture(file) {
    return !!file.mimetype?.startsWith('image/');
  },

  // A small copy of the picture, made by the server: a list of full-size photos would load for minutes.
  previewUrl(filename) {
    return `/api/media/previews/${filename}`;
  },

  iconOfFile(file) {
    if (this.isPicture(file)) return 'image';
    return file.mimetype?.startsWith('video/') ? 'video' : 'file';
  },

  async handleFileSelect(event) {
    await this.uploadFile(event.target.files[0]);
    event.target.value = '';
  },

  // Returns the new file, or nothing when it did not work.
  async uploadFile(file) {
    if (!file) return undefined;
    let saved;
    await this.work('upload', this.t('errUpload'), async () => {
      const body = new FormData();
      body.append('file', file);
      saved = await this.api('/api/media/upload', { method: 'POST', body });
      this.addToast(this.t('uploaded'));
      await Promise.all([this.fetchMedia(), this.fetchStorage()]);
    });
    return saved;
  },

  async deleteMedia(id) {
    const file = this.mediaList.find((item) => item.id === id);
    if (!file) return;
    if (file.used_in_commands) {
      const users = this.commands
        .filter((cmd) => Number(cmd.media_id) === id)
        .map((cmd) => this.wordsOf(cmd).join(', ') || this.t('match_every_message'))
        .concat(this.scheduledMessages.filter((item) => item.media_id === id).map((item) => this.scheduleName(item)));
      const message = users.length
        ? this.t('errFileInUse', { commands: users.join(', ') })
        : this.t('errFileInUseUnknown');
      return void this.addToast(message, 'error');
    }
    if (!(await this.confirmDanger(this.t('delete'), this.t('confirmDeleteFile', { name: file.original_name })))) return;
    await this.work(`file${id}`, this.t('errDelete'), async () => {
      await this.api(`/api/media/${id}`, { method: 'DELETE' });
      this.mediaList = this.mediaList.filter((item) => item.id !== id);
      this.addToast(this.t('deleted'));
      this.fetchStorage();
    });
  },
};
