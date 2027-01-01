// The short messages in the corner, like "Saved".

DashboardParts.toasts = {
  addToast(message, type = 'success') {
    const id = Date.now() + Math.random();
    this.toasts.push({ id, message, type });
    setTimeout(() => this.removeToast(id), type === 'error' ? 7000 : 3500);

    const box = this.$refs.toasts;
    if (!box?.showPopover) return; // an older browser
    if (box.matches(':popover-open')) box.hidePopover();
    box.showPopover(); // what is opened last is on top, also in front of a window
  },

  removeToast(id) {
    this.toasts = this.toasts.filter((toast) => toast.id !== id);
  },
};
