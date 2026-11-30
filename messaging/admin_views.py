"""後台「寄送電郵」：用 DEFAULT_FROM_EMAIL（info@tabuney.com）手動寄信。

走專案的 EMAIL_BACKEND（Resend SMTP），成功寄出的信會被 LoggingSMTPBackend 記進 EmailLog，
所以會算進 admin 首頁的寄信用量。
"""

import logging
import re

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse

logger = logging.getLogger(__name__)

# 一次最多寄幾位收件人：Resend 免費方案每天只有 100 封，避免手滑把額度燒光
MAX_RECIPIENTS = 20


def sender_choices():
    """可選的寄件地址：DEFAULT_FROM_EMAIL 在最前面當預設，再加 hinarthur@tabuney.com。
    都必須是 Resend 已驗證網域下的地址。"""
    addrs = [settings.DEFAULT_FROM_EMAIL, *getattr(settings, "ADMIN_EXTRA_SENDERS", ["hinarthur@tabuney.com"])]
    return [(a, a) for a in dict.fromkeys(addrs)]


class SendEmailForm(forms.Form):
    from_email = forms.ChoiceField(label="寄件人")
    to = forms.CharField(
        label="收件人", widget=forms.Textarea(attrs={"rows": 2, "cols": 70}),
        help_text=f"多位用逗號、分號或換行分隔，最多 {MAX_RECIPIENTS} 位。每位收件人各寄一封，彼此看不到對方。",
    )
    reply_to = forms.EmailField(label="Reply-To（選填）", required=False,
                                help_text="留空則對方回信會回到寄件地址。")
    subject = forms.CharField(label="主旨", max_length=200, widget=forms.TextInput(attrs={"size": 80}))
    body = forms.CharField(label="內容（純文字）", widget=forms.Textarea(attrs={"rows": 14, "cols": 80}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["from_email"].choices = sender_choices()

    def clean_to(self):
        raw = self.cleaned_data["to"]
        addrs = []
        for item in re.split(r"[,;\s]+", raw):
            item = item.strip()
            if not item:
                continue
            try:
                validate_email(item)
            except forms.ValidationError:
                raise forms.ValidationError(f"不是有效的 email：{item}")
            if item.lower() not in (a.lower() for a in addrs):
                addrs.append(item)
        if not addrs:
            raise forms.ValidationError("請填至少一位收件人。")
        if len(addrs) > MAX_RECIPIENTS:
            raise forms.ValidationError(f"一次最多 {MAX_RECIPIENTS} 位，目前 {len(addrs)} 位。")
        return addrs


@staff_member_required
def send_email(request):
    form = SendEmailForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        sent, failed = 0, []
        for addr in data["to"]:
            msg = EmailMessage(
                data["subject"], data["body"], data["from_email"], [addr],
                reply_to=[data["reply_to"]] if data["reply_to"] else None,
            )
            try:
                sent += msg.send()
            except Exception as e:
                logger.exception("admin send_email failed: %s", addr)
                failed.append(f"{addr}（{e}）")
        if sent:
            messages.success(request, f"✅ 已從 {data["from_email"]} 寄出 {sent} 封。")
        if failed:
            messages.error(request, "❌ 寄送失敗：" + "；".join(failed))
        if not failed:
            return redirect(reverse("admin_send_email"))

    from django.contrib import admin
    return TemplateResponse(request, "admin/messaging/send_email.html", {
        **admin.site.each_context(request),
        "title": "寄送電郵",
        "form": form,
        "backend_ready": bool(settings.EMAIL_HOST_PASSWORD),
    })
