"""
Everything that talks to WhatsApp (through WAHA, https://waha.devlike.pro).

The rest of the bot uses it like this:

    from app import whatsapp
    await whatsapp.send_text(chat_id, "hello")

- client.py     the connection
- sending.py    texts, stickers, pictures, videos, files, deleting
- incoming.py   reading a message: who, what, reply to what
- media.py      getting the photo, video or voice note of a message
- ids.py        phone numbers and hidden ids (LID)
- identity.py   who is the sender, the owner, the bot
- groups.py     members and admins
- session.py    start, stop, QR code

The files in this folder also call each other through `whatsapp.<name>`, so a test has to
replace a function in one place only.
"""

from app.whatsapp.client import api_url, close_http_client, get_headers, get_http_client
from app.whatsapp.groups import (
    RemovalResult,
    get_group_admin_status,
    get_group_name,
    get_group_participants,
    get_groups_membership,
    get_groups_without_bot,
    remove_group_participants,
)
from app.whatsapp.identity import (
    get_admin_identity,
    get_bot_identity,
    get_sender_name,
    is_bot_addressed,
    name_of_bot_as_mention,
    normalize_chat_id,
    resolve_sender_identity,
)
from app.whatsapp.ids import (
    belongs_to,
    id_text,
    id_variants,
    load_hidden_ids,
    looks_like_lid,
    prime_contact_cache,
    resolve_lid_to_phone,
    resolve_lids_to_phones,
    update_lid_cache,
)
from app.whatsapp.incoming import (
    Subject,
    as_dict,
    extract_mentioned_jids,
    extract_quoted_message_id,
    extract_quoted_target,
    extract_quoted_text,
    find_subject,
    is_file_data,
    is_media_message,
    message_id_variants,
    text_of,
)
from app.whatsapp.media import (
    Media,
    download_media,
    extract_inline_base64_media,
    fetch_message_media_from_waha,
    fetch_message_sticker_audio_from_waha,
    get_media,
    get_recent_messages,
    is_low_res_thumbnail,
    sticker_audio_of,
)
from app.whatsapp.sending import (
    delete_message,
    keep_typing,
    send_file,
    send_image,
    send_sticker,
    send_text,
    send_typing,
    send_video,
    stop_typing,
    tell_owner,
)
from app.whatsapp.session import (
    configure_waha_webhook,
    connect_webhook,
    get_qr_code,
    get_sessions,
    restart_session,
    sign,
    start_session,
    stop_session,
)
