"""Texts of the group admin commands: kick, ban, delete, right hand, and the group alert."""

from app.bot_texts.definitions import BotMessage

MODERATION_TEXTS = [
    BotMessage(
        key="err_bot_not_admin",
        name="البوت ليس مشرفاً",
        name_en="Bot Is Not Admin",
        description="رسالة الخطأ عند محاولة استخدام أوامر المشرفين والبوت ليس مشرفاً في المجموعة",
        description_en="Error when an admin command is used while the bot lacks admin permissions in the group",
        default_text="the bot is not an admin",
    ),
    BotMessage(
        key="err_ban_missing_target",
        name="عدم تحديد مستخدم للحظر",
        name_en="Missing Ban Target",
        description="رسالة الخطأ عند استخدام أمر الحظر بدون الرد على رسالة المستخدم",
        description_en="Error when ban is used without replying to a target message",
        default_text=(
            "⚠️ يرجى الرد (Quote/Reply) على رسالة المستخدم المطلوب حظره مع كتابة '-ban'.\n"
            "Please reply to the target user's message with '-ban' to ban them."
        ),
    ),
    BotMessage(
        key="err_unban_missing_target",
        name="عدم تحديد مستخدم لإلغاء الحظر",
        name_en="Missing Unban Target",
        description="رسالة الخطأ عند استخدام أمر إلغاء الحظر بدون الرد على رسالة المستخدم",
        description_en="Error when unban is used without replying to a target message",
        default_text=(
            "⚠️ يرجى الرد (Quote/Reply) على رسالة المستخدم المطلوب إلغاء حظره مع كتابة '-unban'.\n"
            "Please reply to the target user's message with '-unban' to unban them."
        ),
    ),
    BotMessage(
        key="err_righthand_missing_target",
        name="عدم تحديد مستخدم لليد اليمنى",
        name_en="Missing Right Hand Target",
        description="رسالة الخطأ عند إضافة أو إزالة اليد اليمنى بدون منشن أو رد",
        description_en="Error when adding or removing right hand assistant without mention or reply",
        default_text="⚠️ Please mention a user (@user) or reply to their message with '-add right hand'.",
    ),
    BotMessage(
        key="sys_kick_confirmation",
        name="تأكيد طرد عضو (-اطرد)",
        name_en="Kick Confirmation Reply",
        description="الرسالة التأكيدية بعد طرد عضو من المجموعة",
        description_en="Confirmation reply sent in group after successfully kicking a member",
        default_text="@{mention} kicked",
        legacy_setting_key="kick_response_template",
        placeholders=("{mention}", "{phone}"),
    ),
    BotMessage(
        key="sys_ban_confirmation",
        name="تأكيد حظر مستخدم (ban)",
        name_en="Ban Confirmation Reply (ban)",
        description="الرسالة التأكيدية بعد حظر مستخدم من استخدام البوت",
        description_en="Confirmation reply sent after banning a user from bot commands",
        default_text="@{mention} banned",
        legacy_setting_key="ban_response_template",
        placeholders=("{mention}", "{phone}"),
    ),
    BotMessage(
        key="sys_unban_confirmation",
        name="تأكيد إلغاء حظر مستخدم (unban)",
        name_en="Unban Confirmation Reply (unban)",
        description="الرسالة التأكيدية بعد إلغاء حظر مستخدم",
        description_en="Confirmation reply sent after lifting a user ban",
        default_text="@{mention} unbanned",
        legacy_setting_key="unban_response_template",
        placeholders=("{mention}", "{phone}"),
    ),
    BotMessage(
        key="sys_righthand_added",
        name="إضافة مساعد المشرف (Right Hand)",
        name_en="Right Hand Added Notification",
        description="إشعار نجاح إضافة عضو لقائمة اليد اليمنى",
        description_en="Notice sent when a member is granted right-hand assistant status",
        default_text="✅ Added {added} to Right Hand",
        placeholders=("{count}", "{added}", "{list}"),
    ),
    BotMessage(
        key="sys_righthand_removed",
        name="إزالة مساعد المشرف (Right Hand)",
        name_en="Right Hand Removed Notification",
        description="إشعار نجاح إزالة عضو من قائمة اليد اليمنى",
        description_en="Notice sent when a member's right-hand assistant status is revoked",
        default_text="✅ Removed {removed} from Right Hand",
        placeholders=("{count}", "{removed}", "{list}"),
    ),
    BotMessage(
        key="sys_group_alert",
        name="تنبيه إضافة البوت لمجموعة",
        name_en="Bot Added to Group Alert",
        description="رسالة التنبيه المرسلة لخاص المشرف عند إضافة البوت لمجموعة جديدة",
        description_en="Direct message alert sent to bot owner when bot is added to a new group",
        default_text=(
            "🚨 *تنبيه: تمت إضافة البوت إلى مجموعة جديدة!*\n\n"
            "📌 *اسم المجموعة:* {group_name}\n"
            "👤 *تمت الإضافة بواسطة:* {added_by}\n"
            "📅 *الوقت:* {time}"
        ),
        legacy_setting_key="group_alert_template",
        placeholders=("{group_name}", "{group_id}", "{added_by}", "{time}"),
    ),
]
