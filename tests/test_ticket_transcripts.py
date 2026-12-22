"""Security tests for rendered ticket transcript HTML."""

import datetime
from types import SimpleNamespace

from services.ticket_transcripts import _render_ticket_transcript


def _message(*, avatar_url="", attachment_url="", content_type="application/pdf", filename='report"><script>alert(1)</script>.pdf'):
    author = SimpleNamespace(
        display_name='<Admin "test">',
        display_avatar=SimpleNamespace(url=avatar_url),
        bot=False,
    )
    attachments = []
    if attachment_url:
        attachments.append(
            SimpleNamespace(
                filename=filename,
                url=attachment_url,
                content_type=content_type,
            )
        )
    return SimpleNamespace(
        author=author,
        created_at=datetime.datetime(2026, 1, 2, 3, 4, tzinfo=datetime.timezone.utc),
        content='<script>alert("x")</script>',
        attachments=attachments,
        embeds=[],
        edited_at=None,
    )


def test_transcript_rejects_javascript_and_non_https_media_urls():
    html = _render_ticket_transcript(
        "support",
        [
            _message(
                avatar_url="javascript:alert(1)",
                attachment_url="javascript:alert(document.cookie)",
            )
        ],
    )

    assert "javascript:" not in html
    assert "src=\"javascript:" not in html
    assert "href=\"javascript:" not in html
    assert "avatar-fallback" in html
    assert "report&quot;&gt;&lt;script&gt;alert(1)&lt;/script&gt;.pdf" in html
    assert "<script>alert(\"x\")</script>" not in html


def test_transcript_keeps_absolute_https_media_urls():
    html = _render_ticket_transcript(
        "support",
        [
            _message(
                avatar_url="https://cdn.example/avatar.png",
                attachment_url="https://cdn.example/files/report.pdf",
            )
        ],
    )

    assert 'src="https://cdn.example/avatar.png"' in html
    assert 'href="https://cdn.example/files/report.pdf"' in html


def test_transcript_rejects_credentials_and_invalid_ports_in_urls():
    html = _render_ticket_transcript(
        "support",
        [
            _message(
                avatar_url="https://user:pass@cdn.example/avatar.png",
                attachment_url="https://cdn.example:444/report.pdf",
                filename="report.pdf",
            )
        ],
    )

    assert "user:pass@" not in html
    assert ":444" not in html
    assert "avatar-fallback" in html
    assert "report.pdf" in html
    assert 'href="https://cdn.example:444/report.pdf"' not in html

def test_transcript_does_not_inline_svg_or_unknown_image_formats():
    svg_html = _render_ticket_transcript(
        "support",
        [_message(attachment_url="https://cdn.example/files/diagram.svg", content_type="image/svg+xml", filename="diagram.svg")],
    )
    unknown_html = _render_ticket_transcript(
        "support",
        [_message(attachment_url="https://cdn.example/files/unknown.bin", content_type="image/x-custom", filename="unknown.bin")],
    )

    assert 'class="attachment file-attachment"' in svg_html
    assert "<img src=" not in svg_html
    assert "diagram.svg" in svg_html
    assert 'class="attachment file-attachment"' in unknown_html
    assert "<img src=" not in unknown_html
    assert "unknown.bin" in unknown_html


def test_transcript_still_inlines_supported_raster_images():
    html = _render_ticket_transcript(
        "support",
        [_message(attachment_url="https://cdn.example/files/photo.webp", content_type="image/webp; charset=binary", filename="photo.webp")],
    )

    assert "image-attachment" in html
    assert '<img src="https://cdn.example/files/photo.webp"' in html
