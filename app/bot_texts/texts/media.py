"""Texts of the media features: stickers, video downloads and saving to the media library."""

from app.bot_texts.definitions import BotMessage

MEDIA_TEXTS = [
    BotMessage(
        key="err_sticker_no_media",
        name="لم يتم العثور على وسائط للملصق",
        name_en="Sticker: No Media Found",
        description="رسالة الخطأ عند إرسال أمر الملصق بدون صورة أو فيديو أو ملصق",
        description_en="Error when sticker command is used without an attached or quoted photo/video",
        default_text=(
            "⚠️ لم يتم العثور على صورة أو فيديو أو ملصق لتحويله. أرسل الصورة واكتب 'ستكرها' أو 'لصقها' كتعليق، "
            "أو قم بالرد على أي صورة أو ملصق بكلمة 'ستكرها' أو 'لصقها'."
        ),
        default_text_en="⚠️ No image, video, or sticker found. Send or reply to media with `-sticker` (or `-s`).",
        legacy_setting_key="sticker_error_no_media",
    ),
    BotMessage(
        key="err_sticker_failed",
        name="فشل تحويل الملصق",
        name_en="Sticker: Conversion Failed",
        description="رسالة الخطأ عند تعذر تحويل الملف إلى ملصق",
        description_en="Error when media file fails to convert into WhatsApp sticker format",
        default_text="❌ تعذر تحويل هذا الملف إلى ملصق. يرجى تجربة ملف آخر.",
        default_text_en="❌ Failed to convert this file into a sticker. Please try another file.",
        legacy_setting_key="sticker_error_failed",
    ),
    BotMessage(
        key="err_video_youtube",
        name="تعذر تحميل فيديو يوتيوب",
        name_en="Video: YouTube Failed",
        description="رسالة للمشرف عند فشل التحميل من يوتيوب",
        description_en="Sent to admins when a YouTube video could not be downloaded",
        default_text=(
            "⚠️ *تعذر تحميل فيديو يوتيوب*\n\n"
            "حاول السيرفر التحميل والتحديث التلقائي لكن العملية فشلت.\n"
            "يمكن لمالك البوت إصلاح ذلك في لوحة التحكم: *الميزات ← تحميل المقاطع ← تسجيل الدخول إلى يوتيوب*، "
            "ثم «فحص الآن» أو «تحديث البرنامج».{reason}"
        ),
        default_text_en=(
            "⚠️ *Failed to download YouTube video*\n\n"
            "The server tried to download the video and to update itself, but it did not work.\n"
            "The owner of the bot can repair this on the dashboard: *Features > Video downloads > YouTube login*, "
            "then \"Check now\" or \"Update the program\".{reason}"
        ),
        placeholders=("{reason}",),
    ),
    BotMessage(
        key="err_video_instagram",
        name="تعذر تحميل فيديو إنستقرام",
        name_en="Video: Instagram Failed",
        description="رسالة للمشرف عند فشل التحميل من إنستقرام",
        description_en="Sent to admins when an Instagram reel, post or story could not be downloaded",
        default_text=(
            "⚠️ *تعذر التحميل من إنستغرام*\n\n"
            "تعذر الوصول إلى هذا المنشور، يرجى التأكد من أن الحساب عام والمنشور متاح والمحاولة مجدداً."
        ),
        default_text_en=(
            "⚠️ *Failed to download from Instagram*\n\n"
            "Please make sure the account is public and the post is available, then try again."
        ),
    ),
    BotMessage(
        key="err_video_too_long",
        name="فيديو إنستقرام أطول من 3 دقائق",
        name_en="Video: Longer Than 3 Minutes",
        description="رسالة للجميع عندما يكون فيديو إنستقرام أطول من 3 دقائق",
        description_en="Sent to everybody when an Instagram video is longer than 3 minutes",
        default_text="⚠️ هذا الفيديو أطول من 3 دقائق، لذلك لا يمكن تحميله.",
        default_text_en="⚠️ This video is longer than 3 minutes, so it cannot be downloaded.",
    ),
    BotMessage(
        key="err_video_x",
        name="تعذر تحميل فيديو منصة X",
        name_en="Video: No Media in X Post",
        description="رسالة للمشرف عند عدم احتواء منشور X على فيديو أو متحركة",
        description_en="Sent to admins when an X (Twitter) link does not contain a video or GIF",
        default_text=(
            "⚠️ *تعذر تحميل مقطع منصة X*\n\n"
            "تأكد من أن المنشور يحتوي على فيديو أو متحركة وليس نصاً أو صورة فقط."
        ),
        default_text_en=(
            "⚠️ *Failed to download X video*\n\n"
            "Make sure the post contains a video or GIF, not text or photos only."
        ),
    ),
    BotMessage(
        key="err_video_tiktok",
        name="تعذر تحميل فيديو تيك توك",
        name_en="Video: TikTok Failed",
        description="رسالة للمشرف عند فشل التحميل من تيك توك",
        description_en="Sent to admins when a TikTok video could not be downloaded",
        default_text=(
            "⚠️ *تعذر تحميل فيديو تيك توك*\n\nتأكد من أن المقطع متاح وليس ألبوم صور وحاول مجدداً."
        ),
        default_text_en=(
            "⚠️ *Failed to download TikTok video*\n\n"
            "Make sure the video is public and not a photo slideshow, then try again."
        ),
    ),
    BotMessage(
        key="err_video_send",
        name="تعذر إرسال الفيديو بعد تحميله",
        name_en="Video: Sending Failed",
        description="رسالة للمشرف عندما يرفض واتساب الفيديو",
        description_en="Sent to admins when WhatsApp refused the downloaded video",
        default_text="⚠️ *تم تحميل الفيديو لكن تعذر إرساله عبر واتساب*\n\n`{reason}`",
        default_text_en="⚠️ *Failed to send downloaded video via WhatsApp*\n\n`{reason}`",
        placeholders=("{reason}",),
    ),
    BotMessage(
        key="err_saveit_no_media",
        name="لم يتم العثور على وسائط للحفظ",
        name_en="Save-It: No Media Found",
        description="رسالة الخطأ عند استخدام saveit بدون وسائط مرفقة أو بالرد",
        description_en="Error when -saveit is used without media attached or quoted",
        default_text="⚠️ لم يتم العثور على وسائط لحفظها. أرسل الصورة أو الفيديو مع كتابة 'saveit' أو قم بالرد على أي وسائط بكلمة 'saveit'.",
        default_text_en="⚠️ No media found to save. Send or reply to media with `-saveit` (or `-save`).",
    ),
    BotMessage(
        key="sys_sticker_trimmed",
        name="إشعار اقتصاص الملصق المتحرك",
        name_en="Animated Sticker Trimmed Notice",
        description="إشعار عند اقتصاص الملصق المتحرك لتجاوزه الحد الأقصى المسموح في واتساب",
        description_en="Notice sent when an animated sticker video is trimmed to fit WhatsApp limits",
        default_text=(
            "⚠️ تم الوصول للحد الأقصى للملصق المتحرك في واتساب.\n"
            "✂️ تم تحويل أول {used} ثانية إلى ملصق.\n"
            "⏱️ تم استبعاد {cut} ثانية غير مشمولة من نهاية الفيديو."
        ),
        default_text_en=(
            "⚠️ Reached WhatsApp's maximum animated sticker limit.\n"
            "✂️ Converted the first {used}s into a sticker.\n"
            "⏱️ Excluded {cut}s from the end of the video."
        ),
        legacy_setting_key="sticker_trimmed_notice",
        placeholders=("{used}", "{cut}", "{total}"),
    ),
    BotMessage(
        key="sys_sticker_no_sound",
        name="ملصق بصوت: الملف بلا صوت",
        name_en="Sound Sticker: File Has No Sound",
        description="إشعار عند طلب ملصق بصوت (ص) من ملف ليس فيه صوت",
        description_en="Notice when a sticker with sound (ص) is requested for a file without sound",
        default_text="🔇 لا يوجد صوت في هذا الملف، تم تحويله إلى ملصق عادي بدون صوت.",
        default_text_en="🔇 This file has no audio, so it was converted to a regular sticker without sound.",
    ),
    BotMessage(
        key="sys_sticker_sound_expired",
        name="ملصق بصوت: الصوت لم يعد متاحاً",
        name_en="Sound Sticker: Sound Expired",
        description="إشعار عندما لا يحتفظ واتساب بصوت الملصق الأصلي",
        description_en="Notice when WhatsApp no longer keeps the sound of the original sticker",
        default_text="🔇 تعذر استرجاع صوت هذا الملصق (قد يكون الصوت منتهي الصلاحية)، تم إرساله بدون صوت.",
        default_text_en="🔇 Could not retrieve this sticker's audio (it may have expired), so it was sent without sound.",
    ),
    BotMessage(
        key="sys_sticker_cutout_failed",
        name="تعذرت إزالة خلفية الملصق",
        name_en="Sticker: Background Not Removed",
        description="إشعار عند طلب إزالة الخلفية (ش) من صورة لا يظهر فيها شخص أو شيء واضح",
        description_en="Notice when background removal (ش) finds no clear person or object in the picture",
        default_text="✂️ لم أتمكن من إزالة خلفية هذه الصورة، لذلك سأرسل الملصق بخلفيته. جرّب صورة يظهر فيها شخص أو شيء بوضوح.",
        default_text_en="✂️ I couldn't remove this picture's background, so the sticker will keep it. Try a picture with a clear person or object.",
    ),
    BotMessage(
        key="sys_sticker_cutout_still_only",
        name="إزالة الخلفية للصور الثابتة فقط",
        name_en="Sticker: Background Removal Is for Still Pictures",
        description="إشعار عند طلب إزالة الخلفية (ش) من فيديو أو GIF أو ملصق متحرك",
        description_en="Notice when background removal (ش) is requested for a video, GIF, or animated sticker",
        default_text="✂️ إزالة الخلفية تعمل مع الصور والملصقات الثابتة فقط، لذلك سأرسل الملصق المتحرك بخلفيته.",
        default_text_en="✂️ Background removal only works on photos and still stickers, so the animated sticker will keep its background.",
    ),
    BotMessage(
        key="sys_video_caption",
        name="تعليق الفيديو المحمّل (-حملها)",
        name_en="Downloaded Video Caption",
        description="النص المرفق كتعليق مع الفيديو المحمّل (فارغ افتراضياً)",
        description_en="Caption attached to downloaded video files (empty by default)",
        default_text="",
        legacy_setting_key="video_download_caption",
        placeholders=("{url}",),
    ),
    BotMessage(
        key="sys_saveit_success",
        name="تأكيد حفظ الوسائط (-saveit)",
        name_en="Save-It Confirmation (-saveit)",
        description="الرسالة التأكيدية بعد حفظ الوسائط في المكتبة بنجاح",
        description_en="Confirmation reply sent after saving media into dashboard library",
        default_text=(
            "✅ *تم الحفظ بنجاح في مكتبة الوسائط!*\n\n"
            "📁 *الاسم:* `{name}`\n"
            "📊 *النوع:* {type}\n"
            "💾 *الحجم:* {size}\n"
            "🌐 متاح الآن في صفحة مكتبة الوسائط."
        ),
        default_text_en=(
            "✅ *Saved to Media Library!*\n\n"
            "📁 *Name:* `{name}`\n"
            "📊 *Type:* {type}\n"
            "💾 *Size:* {size}\n"
            "🌐 Available now on the Media library page."
        ),
        legacy_setting_key="saveit_response_template",
        placeholders=("{name}", "{type}", "{size}"),
    ),
]
