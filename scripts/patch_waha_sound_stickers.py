"""
Idempotent runtime patcher for the WAHA WEBJS container: animated sound stickers, videos on ARM, and no stored copies.

Run on the computer where the WAHA container is running:
    python3 scripts/patch_waha_sound_stickers.py --container waha-bot-waha --restart

What it patches inside `/app`:
1. `dist/structures/chatting.dto.js`: whitelists optional `stickerAudio` on `MessageStickerRequest`.
2. `dist/core/engines/webjs/session.webjs.core.js`: forwards `request.stickerAudio` into WWebJS options.
3. `node_modules/whatsapp-web.js/src/Client.js`: forwards `options.stickerAudio` to `internalOptions`.
4. `node_modules/whatsapp-web.js/src/util/Injected/Utils.js`: adds `processStickerAudioData` and attaches uploaded
5. `dist/core/engines/webjs/session.webjs.core.js` (`checkBrowserIsChrome`): allows `devlikeapro/waha:arm` Chromium 156+ (which includes `libopenh264`) to execute `sendVideo` in WEBJS on ARM64 hosts.
6. `dist/core/engines/webjs/session.webjs.core.js` and `dist/core/abc/session.abc.js`: WhatsApp Web stores a copy of every
   picture, video and sticker it sees and never deletes them (several GB after some weeks). Now they are deleted at every
   start and once an hour. The login and the chats are in other folders and stay.
"""

from __future__ import annotations

import argparse
import subprocess
import sys


DTO_PATH = "/app/dist/structures/chatting.dto.js"
SESSION_CORE_PATH = "/app/dist/core/engines/webjs/session.webjs.core.js"
SESSION_ABC_PATH = "/app/dist/core/abc/session.abc.js"
CLIENT_PATH = "/app/node_modules/whatsapp-web.js/src/Client.js"
UTILS_PATH = "/app/node_modules/whatsapp-web.js/src/util/Injected/Utils.js"


def _docker_read(container: str, path: str) -> str:
    res = subprocess.run(
        ["docker", "exec", container, "cat", path],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return res.stdout


def _docker_write(container: str, path: str, content: str) -> None:
    subprocess.run(
        ["docker", "exec", "-i", container, "sh", "-c", f'cat > "{path}"'],
        input=content,
        text=True,
        encoding="utf-8",
        check=True,
    )


def patch_dto(text: str) -> tuple[str, bool]:
    marker = 'MessageStickerRequest.prototype, "stickerAudio"'
    if marker in text:
        return text, False
    target = '__decorate([\n    (0, properties_dto_1.ReplyToProperty)(),\n    __metadata("design:type", String)\n], MessageStickerRequest.prototype, "reply_to", void 0);'
    if target not in text:
        raise RuntimeError(f"Could not locate target in {DTO_PATH}")
    replacement = (
        target
        + '\n__decorate([\n'
        + '    (0, class_validator_1.IsOptional)(),\n'
        + '    __metadata("design:type", Object)\n'
        + '], MessageStickerRequest.prototype, "stickerAudio", void 0);'
    )
    return text.replace(target, replacement, 1), True


def patch_session_core(text: str) -> tuple[str, bool]:
    marker = "stickerAudio: request.stickerAudio"
    if marker in text:
        return text, False
    target = "options = Object.assign(Object.assign({}, options), { sendMediaAsSticker: true });"
    if target not in text:
        raise RuntimeError(f"Could not locate target in {SESSION_CORE_PATH}")
    replacement = (
        "options = Object.assign(Object.assign({}, options), "
        "{ sendMediaAsSticker: true, stickerAudio: request.stickerAudio });"
    )
    return text.replace(target, replacement, 1), True


def patch_allow_chromium_video(text: str) -> tuple[str, bool]:
    marker = "// Patched: allow H.264-capable Chromium"
    if marker in text:
        return text, False
    target = (
        "    checkBrowserIsChrome() {\n"
        "        if (!version_1.IsChrome) {\n"
        "            const msg = 'Use \"devlikeapro/waha:chrome\" docker image to send video in WEBJS';\n"
        "            throw new common_1.UnprocessableEntityException(msg);\n"
        "        }\n"
        "    }"
    )
    if target not in text:
        raise RuntimeError(f"Could not locate checkBrowserIsChrome target in {SESSION_CORE_PATH}")
    replacement = (
        "    checkBrowserIsChrome() {\n"
        "        // Patched: allow H.264-capable Chromium (e.g. devlikeapro/waha:arm on ARM64)\n"
        "        return;\n"
        "    }"
    )
    return text.replace(target, replacement, 1), True


STORED_COPIES_JS = """    // Patched: WhatsApp Web keeps no stored copies of pictures, videos and files. The login is not in these folders.
    async deleteStoredCopiesBeforeStart() {
        const notDeleted = (err) => this.logger.warn(`Stored copies were not deleted: ${err}`);
        clearInterval(this.storedCopiesTimer);
        this.storedCopiesTimer = setInterval(() => this.deleteStoredCopies().catch(notDeleted), 3600000);
        this.storedCopiesTimer.unref();
        try {
            const profile = require('path').join(this.sessionStore.getSessionDirectory(this.name), `session-${this.name}`, 'Default');
            for (const name of ['Service Worker/CacheStorage', 'Code Cache', 'Cache']) {
                await require('fs/promises').rm(require('path').join(profile, name), { recursive: true, force: true });
            }
        }
        catch (err) {
            notDeleted(err);
        }
    }
    async deleteStoredCopies() {
        const pages = this.whatsapp && this.whatsapp.pupBrowser ? await this.whatsapp.pupBrowser.pages() : [];
        const page = pages.find((one) => one.url().startsWith('https://web.whatsapp.com'));
        if (!page) {
            return;
        }
        const browser = await page.target().createCDPSession();
        try {
            await browser.send('Storage.clearDataForOrigin', { origin: 'https://web.whatsapp.com', storageTypes: 'cache_storage' });
            await browser.send('Network.clearBrowserCache');
            this.logger.info('Deleted the stored copies of WhatsApp Web');
        }
        finally {
            await browser.detach().catch(() => undefined);
        }
    }
"""


def patch_stored_copies(text: str) -> tuple[str, bool]:
    if "deleteStoredCopiesBeforeStart" in text:
        return text, False
    start = "    async start() {\n"
    starting = "        this.status = enums_dto_1.WAHASessionStatus.STARTING;\n        await this.init()"
    stop = "    async stop() {\n        this.shouldRestart = false;\n"
    if any(text.count(target) != 1 for target in (start, starting, stop)):
        raise RuntimeError(f"Could not locate start() and stop() in {SESSION_CORE_PATH}")
    text = text.replace(starting, "        await this.deleteStoredCopiesBeforeStart();\n" + starting)
    text = text.replace(stop, stop + "        clearInterval(this.storedCopiesTimer);\n")
    return text.replace(start, STORED_COPIES_JS + start), True


def patch_cache_size(text: str) -> tuple[str, bool]:
    """Chromium may use 1 GB for each of its own caches. 50 MB are enough."""
    if "--disk-cache-size=52428800" in text:
        return text, False
    target = "--disk-cache-size=1073741824"
    if target not in text:
        raise RuntimeError(f"Could not locate the cache size in {SESSION_ABC_PATH}")
    return text.replace(target, "--disk-cache-size=52428800"), True


def patch_client(text: str) -> tuple[str, bool]:
    marker = "stickerAudio: options.stickerAudio"
    if marker in text:
        return text, False
    target = "sendMediaAsSticker: options.sendMediaAsSticker,"
    if target not in text:
        raise RuntimeError(f"Could not locate target in {CLIENT_PATH}")
    replacement = target + "\n            stickerAudio: options.stickerAudio,"
    return text.replace(target, replacement, 1), True


def patch_utils(text: str) -> tuple[str, bool]:
    changed = False

    send_marker = "window.WWebJS.processStickerAudioData(options.stickerAudio)"
    if send_marker not in text:
        send_target = (
            "        if (options.media) {\n"
            "            mediaOptions =\n"
            "                options.sendMediaAsSticker && !isChannel && !isStatus\n"
            "                    ? await window.WWebJS.processStickerData(options.media)"
        )
        if send_target not in text:
            raise RuntimeError(f"Could not locate sendMessage media block in {UTILS_PATH}")

        after_target = "            delete options.sendMediaAsSticker;\n        }"
        idx = text.find(send_target)
        end_idx = text.find(after_target, idx)
        if end_idx == -1:
            raise RuntimeError(f"Could not locate sendMediaAsSticker cleanup in {UTILS_PATH}")
        insert_pos = end_idx + len("            delete options.sendMediaAsSticker;")
        audio_hook = (
            "\n            if (isStickerWithAudio && options.stickerAudio) {\n"
            "                mediaOptions.stickerAudio = await window.WWebJS.processStickerAudioData(options.stickerAudio);\n"
            "            }\n"
            "            delete options.stickerAudio;"
        )
        # Track original flag before delete
        flag_replace = (
            "        let mediaOptions = {};\n"
            "        const isStickerWithAudio = Boolean(options.sendMediaAsSticker && !isChannel && !isStatus && options.stickerAudio);\n"
            "        if (options.media) {"
        )
        text = text[:insert_pos] + audio_hook + text[insert_pos:]
        text = text.replace("        let mediaOptions = {};\n        if (options.media) {", flag_replace, 1)
        changed = True

    fn_marker = "window.WWebJS.processStickerAudioData ="
    if fn_marker not in text:
        fn_anchor = "    window.WWebJS.processStickerData = async (mediaInfo) => {"
        if fn_anchor not in text:
            raise RuntimeError(f"Could not locate processStickerData anchor in {UTILS_PATH}")
        helper_js = """    window.WWebJS.processStickerAudioData = async (audioInfo) => {
        if (!audioInfo || !audioInfo.data) return undefined;
        const rawMedia = {
            data: audioInfo.data,
            mimetype: 'audio/ogg',
            filename: 'sticker_audio.ogg',
        };
        const file = window.WWebJS.mediaInfoToFile(rawMedia);
        const filehash = await window.WWebJS.getFileHash(file);
        const mediaKey = await window.WWebJS.generateHash(32);
        const controller = new AbortController();
        const uploadedInfo = await window
            .require('WAWebUploadManager')
            .encryptAndUpload({
                blob: file,
                type: 'audio',
                signal: controller.signal,
                mediaKey,
                uploadQpl: window
                    .require('WAWebStartMediaUploadQpl')
                    .startMediaUploadQpl({
                        entryPoint: 'MediaUpload',
                    }),
            });

        return {
            ...uploadedInfo,
            directPath: uploadedInfo.directPath,
            deprecatedMms3Url: uploadedInfo.url,
            mediaKey: uploadedInfo.mediaKey || mediaKey,
            mediaKeyTimestamp: uploadedInfo.mediaKeyTimestamp || Math.floor(Date.now() / 1000),
            filehash: uploadedInfo.filehash || filehash,
            encFilehash: uploadedInfo.encFilehash,
            size: file.size,
            mimetype: audioInfo.mimetype || 'audio/ogg; codecs=opus',
            duration: Number(audioInfo.duration) > 0 ? Math.round(Number(audioInfo.duration)) : 1,
        };
    };

"""
        text = text.replace(fn_anchor, helper_js + fn_anchor, 1)
        changed = True

    anim_marker = "isAnimated: isAnimatedWebp"
    if anim_marker not in text:
        anim_target = (
            "        const stickerInfo = {\n"
            "            ...uploadedInfo,\n"
            "            clientUrl: uploadedInfo.url,\n"
            "            deprecatedMms3Url: uploadedInfo.url,\n"
            "            uploadhash: uploadedInfo.encFilehash,\n"
            "            size: file.size,\n"
            "            type: 'sticker',\n"
            "            filehash,\n"
            "        };"
        )
        if anim_target in text:
            anim_replacement = (
                "        let isAnimatedWebp = false;\n"
                "        try {\n"
                "            const headBytes = new Uint8Array(await file.slice(0, 4096).arrayBuffer());\n"
                "            for (let i = 12; i + 4 <= headBytes.length; i++) {\n"
                "                if (headBytes[i] === 65 && headBytes[i + 1] === 78 && headBytes[i + 2] === 73 && headBytes[i + 3] === 77) {\n"
                "                    isAnimatedWebp = true;\n"
                "                    break;\n"
                "                }\n"
                "            }\n"
                "        } catch (_) {}\n"
                "        const stickerInfo = {\n"
                "            ...uploadedInfo,\n"
                "            clientUrl: uploadedInfo.url,\n"
                "            deprecatedMms3Url: uploadedInfo.url,\n"
                "            uploadhash: uploadedInfo.encFilehash,\n"
                "            size: file.size,\n"
                "            type: 'sticker',\n"
                "            filehash,\n"
                "            isAnimated: isAnimatedWebp,\n"
                "        };"
            )
            text = text.replace(anim_target, anim_replacement, 1)
            changed = True

    return text, changed


def main() -> int:
    parser = argparse.ArgumentParser(description="Patch WAHA WEBJS container: sound stickers, videos on ARM, no stored copies.")
    parser.add_argument("--container", default="waha", help="Docker container name (default: waha)")
    parser.add_argument("--restart", action="store_true", help="Restart the container if any files changed")
    args = parser.parse_args()

    patchers = [
        (DTO_PATH, patch_dto),
        (SESSION_CORE_PATH, patch_session_core),
        (SESSION_CORE_PATH, patch_allow_chromium_video),
        (SESSION_CORE_PATH, patch_stored_copies),
        (SESSION_ABC_PATH, patch_cache_size),
        (CLIENT_PATH, patch_client),
        (UTILS_PATH, patch_utils),
    ]

    any_changed = False
    for path, fn in patchers:
        orig = _docker_read(args.container, path)
        updated, changed = fn(orig)
        if changed:
            _docker_write(args.container, path, updated)
            any_changed = True
            print(f"[PATCHED] {path}")
        else:
            print(f"[OK] {path} already patched")

    if any_changed and args.restart:
        print(f"Restarting container {args.container}...")
        subprocess.run(["docker", "restart", args.container], check=True)
        print("Restart triggered.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
