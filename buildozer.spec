[app]
title = Marz SMS
package.name = marzsms
package.domain = org.marz
source.dir = .
source.include_exts = py,kv,txt,md
version = 1.0.0
requirements = python3,kivy,pyjnius,arabic-reshaper,python-bidi
orientation = portrait
fullscreen = 0

# Android: no SEND_SMS permission is requested. The app opens the SMS composer
# for one contact at a time, and the user taps Send in the messaging app.
android.api = 35
android.minapi = 23
android.ndk = 27c
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 1
