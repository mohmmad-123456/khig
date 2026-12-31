"""Marz SMS - Android helper for preparing individually addressed SMS messages."""
__version__ = "1.0.0"

import os
import sys
from functools import partial

from kivy.app import App
from kivy.clock import Clock
from kivy.metrics import dp, sp
from kivy.utils import platform
from kivy.core.window import Window
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.textinput import TextInput

from contacts_reader import read_contacts

BATCH_SIZE = 50
FILE_PICK_REQUEST = 7104

try:
    import arabic_reshaper
    from bidi.algorithm import get_display

    def rtl(value):
        return get_display(arabic_reshaper.reshape(str(value)))
except Exception:
    def rtl(value):
        return str(value)


class MarzSmsApp(App):
    title = "Marz SMS"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.contacts = []
        self.current_index = 0
        self.sent_count = 0
        self.skipped_count = 0
        self.invalid_count = 0
        self.duplicate_count = 0
        self.pending_confirmation = False
        self.batch_paused = False
        self._android_activity = None

    def build(self):
        Window.clearcolor = (0.965, 0.973, 0.988, 1)
        root = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(9))

        title = Label(
            text=rtl("مدیریت پیامک کارت مرزنشینی"),
            font_size=sp(21), bold=True, color=(0.08, 0.16, 0.30, 1),
            size_hint_y=None, height=dp(42), halign="center", valign="middle"
        )
        root.add_widget(title)

        self.info_label = Label(
            text=rtl("فایل اکسل را انتخاب کن تا مخاطبان بارگذاری شوند."),
            color=(0.16, 0.22, 0.32, 1), font_size=sp(14),
            size_hint_y=None, height=dp(54), halign="right", valign="middle"
        )
        self.info_label.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        root.add_widget(self.info_label)

        import_btn = self._button("انتخاب فایل Excel", (0.12, 0.36, 0.72, 1))
        import_btn.bind(on_release=self.pick_file)
        root.add_widget(import_btn)

        amount_label = self._small_label("مبلغ حق ثبت (تومان) — اختیاری")
        root.add_widget(amount_label)
        self.amount_input = TextInput(
            hint_text="مثلاً ۱۵۰۰۰۰", multiline=False, size_hint_y=None, height=dp(46),
            halign="right", font_size=sp(16), padding=[dp(10), dp(10), dp(10), dp(10)]
        )
        root.add_widget(self.amount_input)

        msg_label = self._small_label("متن پیامک (جای‌گذاری: {نام} و {مبلغ})")
        root.add_widget(msg_label)
        self.message_input = TextInput(
            text=("متقاضی محترم {نام}،\n"
                  "جهت پرداخت حق ثبت کارت مرزنشینی، مبلغ {مبلغ} تومان را واریز فرمایید.\n"
                  "با تشکر"),
            multiline=True, size_hint_y=None, height=dp(150), halign="right",
            font_size=sp(15), padding=[dp(10), dp(10), dp(10), dp(10)]
        )
        root.add_widget(self.message_input)

        self.contact_label = Label(
            text=rtl("هنوز مخاطبی بارگذاری نشده است."), color=(0.12, 0.19, 0.30, 1),
            font_size=sp(14), size_hint_y=None, height=dp(58), halign="right", valign="middle"
        )
        self.contact_label.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        root.add_widget(self.contact_label)

        self.open_btn = self._button("باز کردن پیام برای مخاطب فعلی", (0.12, 0.48, 0.34, 1))
        self.open_btn.bind(on_release=self.open_current_sms)
        self.open_btn.disabled = True
        root.add_widget(self.open_btn)

        action_row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        self.sent_btn = self._button("ارسال شد؛ بعدی", (0.10, 0.43, 0.28, 1))
        self.sent_btn.bind(on_release=self.confirm_sent)
        self.sent_btn.disabled = True
        self.skip_btn = self._button("رد کردن", (0.55, 0.32, 0.20, 1))
        self.skip_btn.bind(on_release=self.skip_current)
        self.skip_btn.disabled = True
        action_row.add_widget(self.sent_btn)
        action_row.add_widget(self.skip_btn)
        root.add_widget(action_row)

        self.next_batch_btn = self._button("شروع دستهٔ بعدی (۵۰ نفر)", (0.30, 0.34, 0.48, 1))
        self.next_batch_btn.bind(on_release=self.continue_batch)
        self.next_batch_btn.disabled = True
        root.add_widget(self.next_batch_btn)

        note = Label(
            text=rtl("هر پیام برای یک نفر باز می‌شود. در برنامهٔ پیامک، دکمهٔ ارسال را خودت بزن؛ سپس به این برنامه برگرد و «ارسال شد؛ بعدی» را انتخاب کن. این برنامه پیامک را خودکار نمی‌فرستد."),
            color=(0.36, 0.40, 0.48, 1), font_size=sp(11),
            size_hint_y=None, height=dp(72), halign="right", valign="middle"
        )
        note.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        root.add_widget(note)

        if platform == "android":
            self._bind_android_activity()
        self._refresh_ui()
        return root

    def _button(self, text, color):
        return Button(
            text=rtl(text), size_hint_y=None, height=dp(48), font_size=sp(14),
            background_normal="", background_color=color, color=(1, 1, 1, 1)
        )

    def _small_label(self, text):
        return Label(
            text=rtl(text), color=(0.18, 0.25, 0.36, 1),
            font_size=sp(12), size_hint_y=None, height=dp(25),
            halign="right", valign="middle"
        )

    def _popup(self, title, message):
        content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        label = Label(text=rtl(message), halign="right", valign="middle", color=(0.1, 0.1, 0.1, 1))
        label.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        content.add_widget(label)
        close_btn = Button(text=rtl("متوجه شدم"), size_hint_y=None, height=dp(44))
        content.add_widget(close_btn)
        popup = Popup(title=rtl(title), content=content, size_hint=(0.88, 0.42), auto_dismiss=False)
        close_btn.bind(on_release=popup.dismiss)
        popup.open()

    def _bind_android_activity(self):
        try:
            from android import activity as android_activity
            self._android_activity = android_activity
            android_activity.bind(on_activity_result=self._on_activity_result)
        except Exception as exc:
            self._popup("خطای اندروید", f"اتصال انتخاب فایل انجام نشد: {exc}")

    def pick_file(self, *_):
        if platform == "android":
            try:
                from jnius import autoclass
                PythonActivity = autoclass("org.renpy.android.PythonActivity")
                Intent = autoclass("android.content.Intent")
                activity = PythonActivity.mActivity
                intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
                intent.addCategory(Intent.CATEGORY_OPENABLE)
                intent.setType("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                activity.startActivityForResult(intent, FILE_PICK_REQUEST)
            except Exception as exc:
                self._popup("انتخاب فایل", f"باز کردن فایل‌گزین ممکن نشد: {exc}")
        else:
            self._open_desktop_file_picker()

    def _open_desktop_file_picker(self):
        from kivy.uix.filechooser import FileChooserListView
        content = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(8))
        chooser = FileChooserListView(filters=["*.xlsx", "*.csv"], path=os.path.expanduser("~"))
        content.add_widget(chooser)
        buttons = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        choose = Button(text=rtl("انتخاب"))
        cancel = Button(text=rtl("انصراف"))
        buttons.add_widget(choose)
        buttons.add_widget(cancel)
        content.add_widget(buttons)
        popup = Popup(title=rtl("انتخاب فایل اکسل یا CSV"), content=content, size_hint=(0.92, 0.88))
        choose.bind(on_release=lambda *_: self._load_local_file(chooser.selection, popup))
        cancel.bind(on_release=popup.dismiss)
        popup.open()

    def _load_local_file(self, selection, popup):
        if not selection:
            self._popup("فایل انتخاب نشده", "یک فایل انتخاب کن.")
            return
        path = selection[0]
        try:
            with open(path, "rb") as stream:
                data = stream.read()
            self._load_contacts(data, path)
            popup.dismiss()
        except Exception as exc:
            self._popup("خطا در خواندن فایل", str(exc))

    def _on_activity_result(self, request_code, result_code, intent):
        if int(request_code) != FILE_PICK_REQUEST or int(result_code) != -1 or intent is None:
            return
        try:
            uri = intent.getData()
            PythonActivity = __import__("jnius").autoclass("org.renpy.android.PythonActivity")
            activity = PythonActivity.mActivity
            pfd = activity.getContentResolver().openFileDescriptor(uri, "r")
            fd = pfd.detachFd()
            with os.fdopen(fd, "rb") as stream:
                data = stream.read()
            self._load_contacts(data, "contacts.xlsx")
        except Exception as exc:
            self._popup("خطا در خواندن فایل", f"فایل اکسل باز نشد: {exc}")

    def _load_contacts(self, data, filename):
        try:
            contacts, invalid, duplicates = read_contacts(data, filename)
        except Exception as exc:
            self._popup("فایل نامعتبر", str(exc))
            return
        if not contacts:
            self._popup("شماره‌ای پیدا نشد", "شماره معتبر با قالب 09xxxxxxxxx در فایل پیدا نشد.")
            return
        self.contacts = contacts
        self.current_index = 0
        self.sent_count = 0
        self.skipped_count = 0
        self.invalid_count = invalid
        self.duplicate_count = duplicates
        self.pending_confirmation = False
        self.batch_paused = False
        self._refresh_ui()
        self._popup(
            "بارگذاری انجام شد",
            f"{len(contacts)} شمارهٔ معتبر و یکتا بارگذاری شد.\n"
            f"ردیف نامعتبر: {invalid}\nشمارهٔ تکراری حذف‌شده: {duplicates}\n"
            "اطلاعات فقط روی همین گوشی پردازش می‌شود."
        )

    def _make_message(self, contact):
        amount = self.amount_input.text.strip() or "[مبلغ]"
        message = self.message_input.text
        return (message.replace("{نام}", contact["name"])
                       .replace("{مبلغ}", amount)
                       .replace("{name}", contact["name"])
                       .replace("{amount}", amount))

    def open_current_sms(self, *_):
        if not self.contacts or self.current_index >= len(self.contacts):
            return
        if self.batch_paused:
            self._popup("پایان دسته", "برای ادامه، دکمهٔ شروع دستهٔ بعدی را بزن.")
            return
        if self.pending_confirmation:
            self._popup("پیام در انتظار تأیید", "پس از ارسال یا لغو پیام در برنامهٔ پیامک، به این برنامه برگرد.")
            return
        contact = self.contacts[self.current_index]
        body = self._make_message(contact)
        if platform == "android":
            try:
                from jnius import autoclass
                PythonActivity = autoclass("org.renpy.android.PythonActivity")
                Intent = autoclass("android.content.Intent")
                Uri = autoclass("android.net.Uri")
                activity = PythonActivity.mActivity
                intent = Intent(Intent.ACTION_SENDTO)
                intent.setData(Uri.parse("smsto:" + contact["phone"]))
                intent.putExtra("sms_body", body)
                activity.startActivity(intent)
                self.pending_confirmation = True
                self._refresh_ui()
            except Exception as exc:
                self._popup("باز کردن پیامک", f"برنامهٔ پیامک باز نشد: {exc}")
        else:
            self._popup("پیش‌نمایش پیام", f"گیرنده: {contact['name']}\n{contact['phone']}\n\n{body}\n\nبرای ارسال واقعی، برنامه را روی اندروید اجرا کن.")

    def confirm_sent(self, *_):
        if not self.pending_confirmation:
            return
        self.sent_count += 1
        self.pending_confirmation = False
        self._advance()

    def skip_current(self, *_):
        if not self.contacts or self.current_index >= len(self.contacts) or self.batch_paused:
            return
        self.skipped_count += 1
        self.pending_confirmation = False
        self._advance()

    def _advance(self):
        self.current_index += 1
        if self.current_index < len(self.contacts) and self.current_index % BATCH_SIZE == 0:
            self.batch_paused = True
        self._refresh_ui()

    def continue_batch(self, *_):
        if self.current_index >= len(self.contacts):
            return
        self.batch_paused = False
        self._refresh_ui()

    def _refresh_ui(self):
        total = len(self.contacts)
        completed = self.sent_count + self.skipped_count
        self.info_label.text = rtl(
            f"کل مخاطبان: {total}   |   تأییدشده: {self.sent_count}   |   ردشده: {self.skipped_count}"
        )
        if total == 0:
            self.contact_label.text = rtl("هنوز مخاطبی بارگذاری نشده است.")
            self.open_btn.disabled = True
            self.sent_btn.disabled = True
            self.skip_btn.disabled = True
            self.next_batch_btn.disabled = True
            return
        if self.current_index >= total:
            self.contact_label.text = rtl("همهٔ مخاطبان بررسی شدند.\n" f"ارسال تأییدشده: {self.sent_count} | ردشده: {self.skipped_count}")
            self.open_btn.disabled = True
            self.sent_btn.disabled = True
            self.skip_btn.disabled = True
            self.next_batch_btn.disabled = True
            return
        batch_no = self.current_index // BATCH_SIZE + 1
        pos_in_batch = self.current_index % BATCH_SIZE + 1
        contact = self.contacts[self.current_index]
        if self.batch_paused:
            self.contact_label.text = rtl(
                f"دستهٔ {batch_no - 1} تکمیل شد.\nبرای ادامهٔ دستهٔ {batch_no} دکمهٔ پایین را بزن."
            )
            self.open_btn.disabled = True
            self.sent_btn.disabled = True
            self.skip_btn.disabled = True
            self.next_batch_btn.disabled = False
            return
        state = "پیام باز شده؛ بعد از ارسال تأیید کن." if self.pending_confirmation else "آمادهٔ باز کردن پیام"
        self.contact_label.text = rtl(
            f"مخاطب {self.current_index + 1} از {total} | دستهٔ {batch_no} | نفر {pos_in_batch} از ۵۰\n"
            f"نام: {contact['name']} | شماره: {contact['phone']}\n{state}"
        )
        self.open_btn.disabled = self.pending_confirmation
        self.sent_btn.disabled = not self.pending_confirmation
        self.skip_btn.disabled = self.pending_confirmation
        self.next_batch_btn.disabled = True

    def on_pause(self):
        return True

    def on_stop(self):
        try:
            if self._android_activity:
                self._android_activity.unbind(on_activity_result=self._on_activity_result)
        except Exception:
            pass


if __name__ == "__main__":
    MarzSmsApp().run()
