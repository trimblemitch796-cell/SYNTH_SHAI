"""Pin the trusted JNI export check and the baseline dirty-tree refusal.

Existing tests only build ELF magic bytes, so these tests embed tiny shared libraries
compiled with Android NDK 27.2.12479018 clang (--target=<triple> -shared -fPIC -nostdlib
-s -Wl,--build-id=none): AArch64 (aarch64-linux-android24), x86_64 (x86_64-linux-android24)
and 32-bit ARM (armv7a-linux-androideabi24). They are read as data, never loaded.
Embedding them means the tests run without a compiler or the NDK.
Standard library only; no Gradle and no network.
"""
import base64
import contextlib
import importlib.util
import io
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent
VOICE_FILE = "android-voice-research/app/src/main/cpp/chat.cpp"
NATIVE_ENTRY = "lib/arm64-v8a/libshai_local.so"
EXPECTED = "Java_org_tuuwanasavi_synthshai_LocalEngine_generate"
EXTRA = "Java_org_tuuwanasavi_synthshai_LocalEngine_extra"
DIRTY = "PR working tree has uncommitted changes; baseline reads HEAD only"
NO_STATUS = "cannot read the PR working tree status"
X86_64_ENTRY = "lib/x86_64/libshai_local.so"
ARM32_ENTRY = "lib/armeabi-v7a/libshai_local.so"
OVERLOAD = EXPECTED + "__Ljava_lang_String_2"
EVIL_PKG = "Java_evil_pkg_LocalEngine_generate"
WEAK_EXTRA = "Java_com_evil_Hook_run"
GENX = EXPECTED + "X"
NO_DYNSYM = "has no dynamic symbol table"


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


calls = load("calls_mutation_pins", "tools/gradle/verify_guard_calls.py")
baseline = load("baseline_mutation_pins", "tools/gradle/verify_guard_baseline.py")

# zlib-compressed libshai_local.so fixtures (see the module docstring for how they were built).
# honest: the expected Java_ export plus ordinary_function (its only Java_ export).
# extra: the expected Java_ export plus LocalEngine_extra.
# zero: ordinary_function only, no Java_ export.
# overload: only the JNI overload LocalEngine_generate__Ljava_lang_String_2 as a Java_ export.
# evilpkg: only Java_evil_pkg_LocalEngine_generate as a Java_ export.
# weak: the expected Java_ export plus a WEAK Java_com_evil_Hook_run.
# x64extra: x86_64 build with the expected export plus LocalEngine_extra.
# arm32extra: 32-bit armeabi-v7a build with the expected export plus LocalEngine_extra.
# undef: the expected Java_ export plus an undefined (imported) Java_com_evil_Imported_call.
# genx: only LocalEngine_generateX as a Java_ export (the expected name plus a trailing X).
# infix: the expected Java_ export plus hook_Java_x, where Java_ is not at the start.
# nodynsym: the honest library with its .dynsym section renamed .xynsym.
# trunc: the honest library cut to 1280 bytes, inside its section headers.
ELF_FIXTURES = {
    "honest": (
        "eNqtVM1u00AQ3sQtCm0PEemholVrCQ4pFMdxkiYpF0AtrVAOtCfExWy8G9tg70brTSAIiT4Cj9EHQOLa"
        "B+DACXHkgngABBckyrrZbWxD+JE6kv1lPs+3OzuzmZc7nbv5XA4o08AbMPEAuCXxw0ySa4GCeM+DOXBB"
        "+DOJuCwe59JYkHxO6qbZopZGUJzoZpPfS2kspsNTujjXstSVr6TxUJ1zIa3L/6NOoTrfwSeOZv5jP1Xz"
        "+1L3Oj/2s7gC0qhquC90F8D5WZzPJXFyVVd1robkV0q/9lM9l2Ni7jSzYuwXPje/lJxXBrgHh9CmzLX5"
        "YPAUEhjBoW9HI8K9yIO+3aEODHaI6xNsu5hgBjkGlCGfQDayewPicJ8SsceydnNJ9uaR6JMp0BO4neh7"
        "7vkByL1YzS0vrJ1ycXy5OMl3UTwbcR0TnLKP2tq1Y81+r4PDgxhjbjXT3+8nJzTZt7Payz7NS3dJ4qzE"
        "QH6fk/6uxK8/xuvt5ac0pOOTJ5ht6Z3Otl5tGaZRA7cJYtRHerlq1Ztmu9ne0K/3XSreXRpwAQGPnTCI"
        "uS6MMNIp0VnDslrVprOuOwEkrj7ELBJllYvqZY/zfrRVqcDx6oZLqRvgiA6Ygw2HhhVOaeCIfpFKEAzD"
        "G31GH2OH66hlmjVYb2yiah3WEO62zEbdQRA2rHav1+2ZFmp3rU1rHQADjUg0CoHhkoHhwcgbM5wBA3t2"
        "j8EQ2x5KeMDg+Bk/jYKh7wCD4YBRuw+RuBwuiNMKMREBkSdW4bB7Lvd/ftLOyQ+Je2fzchxbyPT7oni+"
        "iTuiZKqvCq+C9P8+ewdLcu185t4o3P1NvklblpzST5sjIDNHlK1n9O/yadzOxGfzryVmbmpOa5n5PGX/"
        "ttSq8X82P7X0/NQy+6t170hOfT+S+iNJPFj4c/32JWdmeKV/O6X+Ch8m9k4alwdFf+nfT0dZuyw="
    ),
    "extra": (
        "eNqtVUFv0zAUdpoNlW2Hie0wMbRFgsMGI03Tdm0HB0AbqlAPbEcuwY3dJJDYVeIWhpDYj4DfAsdJXHbg"
        "hBBnLogrEgIhITGc1V4TQ4FJe1L69b28z35+n/v6bKt9u6BpQJoOXoKRB8ANgd8nsrEGKPLPaTAFznB/"
        "IpOn4r6Wx6KIa4I3zqp6HsHsiDeZfT+Xx9l8eo6X1toSvNbFPO6J9FczeV7hP3kS5fl2PjI0cYL9ZM/v"
        "Ct67wtBX8QLIo+zhNuedAadnaT3n+MllX+W5aiJ+fe53PeVzPq2L12vwLqZ+8VP9y+u38y/AHTiADo09"
        "h/X7jyCBCRwETrJLmJ/4MHDa1IXhFvECgh0PExxDhk/CwY9ZDNMaFvVrC0K7+1xHi6PPcTNzL7QnO0B7"
        "uqQtziwfxdL8ldnReeb5s5b2OROT9kFfvryvO+8NsLeTYhpbUvT/cXhIs7oeayN0nBbugsBJgaF4PyX8"
        "rsCvP4frtQpjBGsH5CGON4x2e9MoN0zLrICbBMU0QMZK2a7WrWa9uWZc6XmUf3ZoyDiELHWiMI11YIKR"
        "QYkR12y7Ua67q4YbQuIZAxwnAY8PFzVWfMZ6yUapBIermx6lXogT2o9dbLo0KjFKQ5drQ0phOIiu9mL6"
        "ALvMQA3LqsBqbR2Vq7CCcKdh1aougrBmN7vdTteyUbNjr9urAJholyS7ETA90jd9mPjDCIuBiX2nG8MI"
        "Oz7KeMBkXPyjLBgFLjBjHMbU6UGEAuKBtKwIE56Q+HwVBjun8vuYHsk5+iKwdTxPh7lFRe+z/PnG74ik"
        "SV0lXgL5uaDewTmxdkG5NxK7f6g3a4siJvnj5gxQ5oy0VYX/uZDHTSVfrb+Smcm5Oa4r83vM/k3BlX8P"
        "x/NVz89XXdlfrntLxOT7A8E/EIHGzN/7ty1ilhKX/Ddj+i/xXmbvrD0XB0X/0O8XwybMnA=="
    ),
    "zero": (
        "eNqtVM1u00AQHttpFZoiVQ2HikitBZcEiuM4SZOUS0HAKYe2Ry5h7XVsg+2NbKdqEBJ9BB6CB+iNax+A"
        "AyfOXHgEuIAo62Q3sVcNP1JHsj/P7Hw762929+3T/jNZkoCbAh9g4QEcMHxRyMa6UKTvEqzBKvULmTwR"
        "L6Q8FllcYrxl9l7OI2wseCvZ8c088vk5ZnnpWs8Z7/xOHs9Y+uHNPE/+R96ZUPf4a4IL/1GPa37IeJjx"
        "RLwFeeQaHlHeKlyfpevZpH8u6iplntvTgcI8XrbeaUAi7IUomgyG49BKPBLSsYrycIPlHNCP6kJekF4f"
        "g/RmW6qs70xjW+nYRqZ/1L4oO/culMHn9Htb0PnH5SXJ6jfXgOlVYu4WwxWuMxtfY36Z4bdfs/l0eYkw"
        "fS98ZUf7ar//RG10NV1rwqMQR8TDarVhtDp6r9PbVe+PHELfJvETCn6SOoGfxkwU21gloRq1DaPb6Fg1"
        "1fJR6KgndhRTudikatVNklG8X6+j2eyaQ4jj2zEZR5atWSSoJ4T4lou8sO77J8GDUURe2lai4q6uN1Gr"
        "vYcbLdTEttnV2y0LI9Q2esOhOdQN3DONPaMGoOFJGE8C0JxwrLkodmeRJALNdgfDCAX2wMUZD7TEPk2m"
        "WSjwLNAi24/IYIQwbboD6bICO6QJsUtnSZB5LfuwtGjn4oOhPr+3ZrlFod836POd7hFO433lqEL+/BWF"
        "+mU2tyzsG47lK9abtQqLcf6y8wzCeeZWE/inch53hXxx/c3M3Ze7L+Wr88X6PcZVQLjH5Pw9pgj1+fl+"
        "zGJ8XL/LkAU+rf9ZvyMW04U4539coj/H55naWfvJgvgv/fsNcZ6kBA=="
    ),
    "overload": (
        "eNqtVc9v0zAUdpptGlsPE+UwsWlEYodNjDRN260dl4I2NE09sHFDkyI3dpOMxK4ct1A0if0BHPhvuP"
        "bIgTP/ARJHLnBBYjirvSaB8kPak5Kv79mf/fw+5/X1fvtxQdOAMh28AxMPgJbELzPpWAPMi/ciWABz"
        "wp9JzcvjSMvivIxrkjfNtvQsgqUJbzY9XsriUnZ6hpfk2pK81t0snqt8i1le4R95CtX5jj9xNPMf+6"
        "maP5G894Wxn8dVkEVVwyPBmwPXZ0k+N8XJVV3VuQ5lvFb6VU/13E4CC5eZGYl/dmGtl9y3JjiEA+hQ"
        "5jm8338BCYzhIHDiIeF+7MPAaVMXhvvECwh2PEwwgxw7Tvs0YYWQeM5TzgIBNqAMBQSyodPtE5cHlA"
        "BtRX+wKvVCQruawFDgQe4+aK+OgXa2pq0U71zGlsWzsTQ5x63kLiX1TcWUGeD8eKQ7H1sSk9haTvfv"
        "Fxc0reeVJlK/RekuS5yVGMrxBemfSPz6Y7zeQWGKUO2APMds12i394xKw7TMKnhIEKMBMjYqdm3Hau"
        "40t4x7PY+Kd4eGXEDIEycKk1gHxhgZlBisbtuNyo67abhJsY0BZrGorFzU2PA578W75TIcr256lHoh"
        "jmmfudh0aVTmlIau0JGUw3AQ3e8xeopdbqCGZVVhrb6NKjVYRbjTsOo1F0FYt5vdbqdr2ajZsbftTQ"
        "BMNCTxMAKmR/qmD2N/HOEMmNh3ugxG2PFRygMmxy/55SwYBS4wGQ4ZdXoQifvhgSStCBMxIfbFKhx2"
        "ruW7WJzIOfkh8eCqj47nzuf0viGeb+KOKJrSVeE6yPaD/B0sybULuXuj8OQ3+aZtRcYUf1p/Abn+om"
        "wzx/9cyOJebn4+/2qqF2f6t57r21P2b0qu+lu46qt6tq/quf3Vuo9kTI2PJH+k+nTxz/U7kjErF1f8"
        "D1Pqr/BZau+0vZEHRX/R7yfUCsXj"
    ),
    "evilpkg": (
        "eNqtVM1u00AQXsdpFdocKtJDRFGxRA+tKI7j/DQpl4JaVKEcaA8cuJiNd2Ob2ruRvY0oQqKPwLEPwD"
        "tw7ZEDZ+4ckHgBuCBR1s1uYi+EH6kj2V/m83yzuzObeb3Xe1jQNCBNB+/A1ANgR+D7YpbrgBJ/L4IF"
        "MM/9YiZOxXMtjyXBa0I3y4p6HsHSVDeX/V7J41I+PKdL91oVuurtPJ6K8C/lvK7wjzqJ8nyHnxkq/s"
        "d6suaPhe5tYeyreBPkUdbwgOvmwdVZup/r/OSyrvJca4IvV37tp3xupPeoVJzwO08+gYr7xgSP4Ag6"
        "eBSEzvDIc3rUheEe8QKCHQ8THEOGAY1RQGB84gyOicsCStIcK/q9qujFM94Xi6PPcTfTZ+3lIdBerW"
        "or5VuXXBq/vjTd3zJ/NtO6ZThpBjg9PNedjzsCU25V6ef3iwua7dOk1qIvi8KtCpwTGIrvC8JvC/z6"
        "Y5xvvzCjAb2AHOF42+j1do16x7TMBrhPUEwDZKzX7eaW1d3qbhp3hh7l7z4NGYeQpU4UplwfJhgZlB"
        "hxy7Y79S13w3BDSDxjhOOE11UkNdZ9xobJdq0Gx9lNj1IvxAk9jl1sujSqMUpD14cBqYXhKLo7jOlz"
        "7DIDdSyrAZutNqo3YQPhfsdqNV0EYcvuDgb9gWWjbt9u2xsAmOiEJCcRMD1ybPow8ccMi4GJfWcQww"
        "g7Psp4wGT4BbuMglHgAjPGYUydIUT8dngg3VaECQ9IfJ6Fwf6V3PfFaTunPwTuT+bjOLak9Psaf77x"
        "OyJlsq8S10D+f67ewYrIXVDujcT2b/abtRXBSf2suQGUuSFtQ9GfF/K4q8Sr+29kZmxuLuvKPJ6xfl"
        "do5bifzEs9Py91ZX2Z94Hg5PczoT8ThF/+c/0OBGcpvNR/mFF/iU8za2cNiYOiv/TvJ6mIsRY="
    ),
    "weak": (
        "eNqtVc9v0zAUdpoNlW2Hil4Qk0YEO2xipOmvtR0cBmIIoR62iQPisMyN3SRbaleJWyiaRA8cOHCAI3"
        "8J1/0BO/MfILgjuCAxnNVeE2/lh7QnOV/f5/fZjt/L66uN5sOMpgFpOvgIxh4A6wKt6SRXB1n+nAUz"
        "4BL3pxJxKh5qacwKXhO6SYb0NILcWDednM+n8SpIY1IXn3UodMObCorw4Vxal/lXHUi/3/Znhqb+Yz"
        "9555tC9zUz8lVcBGmUd7jFdZfAxVl8niv8zeW9yveq8nGD84HCN0U8y5/NsxzXYmJmSuO1kYv97Jfa"
        "t6fv9z7knXcmeAz70Kaha7Ne7zkkMIJ9344GhHmRB327SR0YbBDXJ9h2McEhZHikcWjHxn0/sB9Rum"
        "+HPQJoiHwCw4Hd7hGH+ZTE+8/rdxZP6huAA57buxxfc9zk+JYjSqcdaC+3gXawoM3PXT/h4nqq58bv"
        "FXMr8VC4uO6NBBebAYbbh7r9aVfgusB4bkGpm5/HxzRZD6c5FfmfVepbfpZvxPyM8HcEfv81Wm83My"
        "HRTZ/s43DNaDYfGMW6aZllcI+gkPrIWCqWKjWrUWusGLe6LuXPFg0Yh4DFTieIuRaMMDIoMcJqqVQv"
        "1pxlwwkgcY0+DiN+92JRY8ljrButFQpwtLrpUuoGOKK90MEmT2KBURo4PNekEAT9zu1uSPewwwxUt6"
        "wyrFRXUbECywi36la14iAIq6VGu91qWyXUaJVWS8sAmGhAokEHmC7pmR6MvBHDQmBiz26HsINtDyU8"
        "YDL8gp1EwY7vADPEQUjtLkS8glwQH6uDCQ+IPL4Kg60L+a5mx+kc/xC4e9qHR7FZJd+X+fjBa0TKZF"
        "4lLoF0P8kq++fF2hmlbiTunHPepM0LTuon9Seg9Cdpy4o+p6fxiRKvnr+c6OWp/q8rfX/C/g2hlX8r"
        "p/1YT/dlXdlf9oX7gpPzZxrx3J/vb0twFjj/oEcT7l/is+TeCTsSevSX/P0GGATQOA=="
    ),
    "x64extra": (
        "eNqtVUFv0zAUdpIxyjagYjtMFEEkOGwC0jRt13YgtME2TaiHbYILAgU3cZNAEleJWzaEBCckJA678F"
        "84cEDalRPiL0xcKyG4IDGcxW6TiAKT9iTn63t+n/38nv36crW5JgoC4CKBW2CoAbDEUD6RtNVBjn4n"
        "wQQYp/pYwi+LH4U05phdYLxR0pTSCPJDXhTKBrNvTKexANKY5EWxdhivczmNr5j77lSaJ/4njyM/39"
        "Y+MceOsB/P+QbjfRFjPYsXQBp5Djcpbxwcn0TxnKMn53mdZPYqsz/O2IXEOB/FReOVaRYjPfe19m3v"
        "88w7cBf2oI4DSyfd7jPowxD2HD3c8Ykd2tDRm9iA7qpvOT7SLeSjABJ0FA7aJgGMYihIN2ZZ7V7QOl"
        "YovqV4j+IMj/f5FhC280Jh6mRuV4jzGY2lPDvT8pn8a/HO6fE16sDmbtKhjpjncn/9zf776NCP9s5e"
        "WmG6dKgfzl/M3JOfBwc4Wf9BDcV0fmcZ8mfosvkJprcZfv8Vr7cujnpYjv8UBYtys7kil+qKqpTBsm"
        "8G2DHluZJWqamNWuOafLVjYfptYZdQcEmkeG5ka8EQmTL25aCqafVSzZiXDRf6ltxDQehQe7yoPGcT"
        "0gkXi0UYr65YGFsuCnE3MJBiYK9IMHYNWkO/6Lo973onwE+QQWSzrqplWKkumKUKLJuoVVerFcOEsK"
        "o12u1WW9XMRktb0OYBUMwdP9zxgGL5XcWGoR1bSAAUZOvtAHpIt82EBhRCL8mhF/QcAygBcgOsd6Bp"
        "Or4ForA85FOH0KarENg6lnc0OSzn8AfD9UHfjX1zmXqfouMHvSOcxuvK8QpI949cZv9ptraYuTcc23"
        "+INykFZuP8Uf0IZPoRl/kMvy+m8WHGPxt/OdG7U/1eyvT5dNseSINx+d/IoA9L6T4sZfbn69xmNj7f"
        "Z/w+M+Sn/p6/TWZTM3bO/zQi/xwfJPZOygeWaPMf9fsNFdfU/g=="
    ),
    "arm32extra": (
        "eNqVVM1u00AQHjttSNMWQgmiFKmyKlS1ojiOmzRJ4UAE5YDSA1WPoGhtbxyD443sTWhPSIhX4C14Cz"
        "hy4g0QQlx6Q3BBIszaa9WEHGCkz7Pzuzs7O3550HmoKAqklIMtSKUa4n0OPyrM10CDAtoWoQh5aUsR"
        "ByDmIMF5toTmVAkhlBJ7LK8kKCVqmM/Yy2gvbyS4h/LZMsT7Crs6wy6Ql/sffeHOrPj0bI/RDjMoLz"
        "n6DM/wk2IVEqT1TVNcD9ZRQL6CVdSRL2Vk5fyKYA1xU4WSWBe+Nr69+1h+A4/ImHRZ6Hb5aPSCBCQi"
        "Y68bnQa8H/WJ1+0wm/gHgesFtOvSgIaE0/+JoSc8JKIGebfTHPF5fVL5lJN8HZKz/5xMmCLvpYaLxU"
        "yfXqNcRN5DfP81YU626R0veE7Dfa3TeaBVm7qh70I7cELmOdpW1aw1jFajtaPdGroMvxbzOTKfC2Hg"
        "C51FIupoLNDCumk2qw17W7N9ErjamIaRh/okqbbV53wY7VcqJMmuu4y5Po3YKLSpbrNBhTPm23gfQc"
        "X3x4Pbw5A9ozbXnKZh7JJafc+p1siuQ62mUa/ZDiF1s9XrWT3DdFqWuWduQ/sO1kMosTxQqri8b+pG"
        "C/LFC+2CsqAWc0vKRbiklJTL6spcWbkK13KrynVlTd1QNhXQndMgOh2A7gYjvU+ifqLhIejto0Odnn"
        "jOCegc+xMbyMCzQQ+pH7LukDiOF7ggqhjQgCcRhPPQs0acRqBHfUzEiQX/TKJFi5DMj+ingBHPvHzD"
        "sr8LiB/Ye+En+iqgZeY6nYErMlaV70GgN7WfoBtypl7BnzM1P5VvU8bk5TyJf0Qp+x+RfEf6iL3jGV"
        "eTGc9l/MT7rUsu9Mfod4x+b5f/Pt8DuTakLPw+TNUhcJjkGqZ6DYW7M+p9mjmLoCcouDP8fgNMs8U7"
    ),
    "undef": (
        "eNqtVUFvFDcUfjOzkDQJ0ZJUKmooGalBAhEmm80u2VAhtelSKFohiDhxmXhnvLPTzo5XHu+2gUjk0B"
        "8QJA5cqDi2t9567Pbea7mBeqnaY6UKJIRC8GTt7NhKAggseT752d/ze+PPz3cu1r4yDQNks+BXGIwA"
        "Phf476GsrQLD/DsOR+AwH+cy63TsGSoOC7shePs1ZqkI+QHvUHZ+UsUaqJjlpbH2BK/3qYp/ybjHVJ"
        "75Gl4PVJT5rfzN/Nxb7Cf/+TXBA2v3QBQ8DirKf3id8w7D+2uXBr9AaWmcEzC0+79lvmVhXxf2DzPr"
        "TYEfp4aRnYjzqW34n8X/J71NB66gLnIJDVzW6XyHYpSgbugmazFrJk0UujXioehiHIQxdgMcY4oYBk"
        "L9MEZ0zW10Yo+FJO578UjLxd0wcr9utQll2Hc5NwK4PyPOMweKvo0p67PjIkbGEy5xXOd4WZUBGLdW"
        "wFg/YUyNTe/YjvFeyQ/yT93Ppj0vcq+O56tjn+R/NB/kqmPT+eo4PHks1tqwsdKz3Edbt3/7ecuCu6"
        "MA97Zu//5TavuP27iLX45eWX6eX564a5vTj6Zt60/Zd+au8rl6f+6EprsX29skq6eP5P01B3oGEX9W"
        "Xhsz6rkNCdzVlCCOanxZFn4Q8yNi7Al8+rIfz6r5dvrbnJQXOYy/xfS8XatV7fmKU3AW4IvYpyT07V"
        "PzxdJiYWlxadY+0w4I/9ZJxDhELB20otRWRwn2bRLbtFwsVuYXvdO2F6E4sLuYJlw2wql9qslYOzk/"
        "N4f63p2AkCDCCelQDztcVnOMkMjjeoznoqjbOtum5BvsMduvFAoLqFQ+58+X0IKP65VCueT5CJWLS4"
        "1GvVEo+kv14rniaQDHX4uTtRY4Qdxxmihp9i2MgkNxhJx2xMDBTbdBUQu7TZ8ORuAw/D2f3VnCSagV"
        "etwPYX0Lp1PitpHPL0UAabgtHHN70uTeGaq/cz0wxNmbmh4krmb0ZGT0KHXyAe/PuDYlTepB4gyodX"
        "BY239S+DY1vUn09og326ZErVzW7oPEYxneyB7xn8zUsoPqMmh1WbYFjW9bKt7Q1uv5X8i8Ycq794b7"
        "f6nx5f3aFPyCtl6v/ZcFV6a9+55Z6vtnafFLP9fF/nq92cjJmnhw/jeFTfIfCv5DwV8dPfj8Q2HT85"
        "T8P/bRj0Sa2TvbIlEA11+jv1f/H/mD"
    ),
    "infix": (
        "eNqtVL1v00AUf4nbKrQdIrIgKhVLMLSiON9NUpa2ogwoA/2YEJJzsS+2qXMX2ZfQICQ6MHTsf4OQGP"
        "oHMDOxItZKCBYkyjm5a+yD8CH1JPvn97v73bt77/m92mk+TKdSIIcGb2BiAWwK1GfjXB0y/L0A8zDH"
        "7ZnYOhXPUknMCD4ldNPGgZZEyE50s/H5XBJvQBLjuuisPaHr3U7isVh+upjUpf9RJ1Heb+8Ts2f+w5"
        "+M+WOh+5ge2yregSTKGO5y3Rxc3YjOc53fXMZV3qsq+KcKvyV4O/drnuVzMyLmX0fFkY3szOfaF2P7"
        "rZmzTg14hAbIpIFjsn7/OSIoRAPPDIeEuaGLPLNJLeTvEMcj2HQwwQFiGFxKD82R8AhoYHsEBUOz0y"
        "cW8yjhPpe0+/qopgGOeD7rUdw5NjmecGxN0gypF3uQermcWlq8NeKi+qlnJ/eIuLXoUbiozvUYN/pX"
        "4HjvTDM/tARuCozmlpU6+X5xQeP5v8yhyPeCUs/yNzwR8/PC3hf49cd4v1Z6SmKbHjnEwYbebD7Qi3"
        "WjYJRhi9gB9Wx9pViq1AqNWmNNv9tzKH+3qc84+Cwyun7EtVGIbZ0SPaiWSvVizVrVLR8RRx/gIORh"
        "F5vqKy5jvXAjn0fj3Q2HUsfHIe0HFjYs2s0zSn2L55bkfX/QvdcL6DNsMd2uFwplVKmu28UKKtu4XS"
        "9UK5aNULXU6HTanULJbrRL66VVAMMeknDYBcMhfcNFoTtmWAAGds1OgLrYdO2YBQbDR2y0CnU9C4wA"
        "+wE1e8jmxeNAdKwuJnxB6PJdGGpfyX+0MEnn5ENg67LvjtdmlHxf4883XiNSJvMqcQWS/SOj+M+Jvd"
        "NK3Ujc/81542NJcFI/rR+B0o/kWFX0oCXxQFmvnr8c692Jfq8pfX6K/4bQSreXfVhL9mFN8S/7wrbg"
        "5Py50J8LIrv45/jtCq6g8FL/fkr8JT6J+Y6Pd+Ki9l/y9xMvjszN"
    ),
    "nodynsym": (
        "eNqtVM1u00AQXsdtFdoeItJDRavWEhxSKI7jJE1SLoBaWqEcaE+Ii9l4N7bB3o3sTWgQEn0EHqMPgM"
        "S1D8CBE+LIBfEACC5IlHWzm9iG8CN1JPvLfJ5vd3ZmMy932/dyigKkqeANmHgA3Bb4YSbJNUGevxfA"
        "PJjj/kwiLounShrzgleEbpotqWkEhYluNvm9mMZCOjyli3MtCV3pahqP5TkX07rcP+okyvMdfmJo5j"
        "/2kzV/IHSvcyM/i6sgjbKGB1w3By7O4nwu85PLuspz1QW/Wvy1n/K5EhPz55kVYj//ufGlaL/SwX04"
        "gBYNHYv1+88ggREceFY0JMyNXOhZbWpDf5c4HsGWgwkOIcOAhsgjMBxa3T6xmUcJ32NFvbUsevOY98"
        "ng6HLcSfRdeX4IlBdrysri+jkXx5cKk3yX+LMZ1zHBSfuorl8/Va33Gjg+jDHm1jL9/X52RpN9G9de"
        "9GlBuMsCZwX64vu88PcEfv0xWm8/N6UhbY88xeG21m7vaJWmbuhVcIegkHpIK1XMWsNoNVqb2o2eQ/"
        "m7Q33GwWexE/gx14ERRholWlg3zWalYW9otg+Jow1wGPGyikW1kstYL9oul+Fodd2h1PFxRPuhjXWb"
        "BmVGqW/zfpGy7w+Cm72QPsE201DTMKqwVt9ClRqsItxpGvWajSCsm61ut9M1TNTqmFvmBgD60ZBEww"
        "DoDunrLoxcoCPOsBDo2LW6IQyw5aKEB3SGj9h5FAw8G+gh9kNq9SDil8MBcVoBJjwgcvkqDHYu5P4v"
        "TNo5+SFwfzwvR7H5TL8v8ecbvyNSJvsq8RpI/++zd7Ao1s5l7o3Evd/km7QVwUn9tDkCMnNE2kZG/y"
        "6Xxp1MfDb/amLmpua0mpnPU/ZvCa0c/+P5qabnp5rZX657V3Dy+4nQnwji4eKf63cgOCPDS/3bKfWX"
        "+Cixd9KYOCj6S/9+AoYBu0A="
    ),
    "trunc": (
        "eNqtUsFu00AQHSdpFaU9RKSHilatJS4pFMdxkiYpF5BaQCgHyA+YtXdjG+zdaL0JTYVEP4GPQeLar0"
        "AcuSA+AHFCoqyTNbGDKhWJlXaf5u3M7My8fXc6eFzQNEhXET7C0gJ4qPBzKcv1oCzPDajAurRLGb9V"
        "vNTyWFa8puKuW1vFPEJ1GbeWva/lsZp3z8UltdZVXP1OHi/SPjfzcYUbxqWY9jf8KnDpH95LZ/5cxX"
        "0oLOxV3IU8pjN8IePW4f+tpJ5bsvN0rmlfHcXv1v7WM923E6Iyr6ya2OVv3e81970Bz9AU2Yx7tphM"
        "3iCKYjQN7HhGhR/7KLAHzEXhKfUCSmyPUMKRIMA4DijiM3s0oa4IGJVv7BQfbCttXkqdTIm+xJOM7t"
        "r5ELS3e9rO5v6cS/zr1WW9W3IfJnPMcOn6Uty/e1m0P+lwMUww4fZW9P15dcWyuv2ZvdJpQ5nbCtcU"
        "huq+ouwnCn/8WuR7WrhGkEFAXxN+rA8GJ3qzZ5hGCx5RzFmA9XrTanfNfrd/qN8be0yeDguFhFAkRh"
        "QmnINignVGdd6xrF6z6x7oboiop08Jj+VYVVK97gsxjo8bDbTIbniMeSGJ2YS7xHBZ1BCMha7UizbC"
        "cBrdH3P2irhCxz3TbKF25wg326iFidMzO20XI9Sx+qORMzIt3HesI+sAwMAzGs8iMDw6MXwU+wtGcD"
        "CIb484iojt44wFhiBnYu6FosAFg5OQM3uMsPwcHiRlRYRKh9iXWQRybvzPfwOlWapB"
    ),
    "genx": (
        "eNqtVM1u00AQXsdtFdoeKtJDRatiCQ6pKI7jJG1SLgWlqEI50J6qXszG3tgu9m603gSCkOgj8Bh9AC"
        "SuPXLgwAnxAjwCXJAo62a3sReFH6kj2V9mPN/s7nybebPXeVzQNCBNB+/BxANgV+CXmWysCYr8vQDm"
        "wRz3ZzJ5Kp5reSyKuCZ402xZzyNYmvBms99LeVzKp+d46V7Lgle+k8dTec7FPK/wjzyJ8nyHX5k38x"
        "/ryZ4/Fbx3hbGv4hrIo+zhAefNgeuzdD83+cllX+W5tkR8rfS7nvK5lfat2L6Kn36oH5fctyZ4AofQ"
        "IdR32GDwAmKYwGHoJCPMgiSAodMhLoz2sB9i5PgIIwoZOgKEeiGGdOT0BthlIcFAW9UfrAhtnnGdLI"
        "4Bx3ZGd+3VIdBer2uri7cvY2l+eWmy32X+bKZ9zMSkGeD08Fx3Pu8KTGPrir4/Li5IVrer3gudFoS7"
        "InBWYCS+zwt/X+C3n+N6+4UpgnRC/BzRHaPTaRvVpmmZNfAQe5SEnlGu2vVtq7Xd2jTu9X3C310SMQ"
        "4RS504SmNdmCDPINigDdtuVrfdDcONIPaNIaIJ76ooapQDxvrJTqUCx9VNnxA/QgkZUBeZLokrjJDI"
        "5XrhShQN4/t9Sk6QywyvaVk1WG9sedU6rHmo27QaddeDsGG3er1uz7K9VtfesjcAML0RTkYxMH08MA"
        "OYBOMIo8BEgdOjMEZO4GU8YDL0kl1mwTh0gUlRRInThx6/Gz5ItxUjzBOSgFdhsHst939hIufkRyGv"
        "my5yi4reN/jznd8RSZO6SrwL8v979Q6WRO2Ccm8iZX2g1JG2KmKSP22OAGWOSNtQ+J8KeWwr+er+a5"
        "mZm5vTujKfp6zfElw5/q/mp56fn7qyvqz7SMTk9zPBPxOBo8U/9+9AxCwlLvkfp/Rf4nFm7awxcVDv"
        "L/r9AiqCu1o="
    ),
}


def identity_env():
    env = os.environ.copy()
    for role in ("AUTHOR", "COMMITTER"):
        env["GIT_%s_NAME" % role] = "Mitchell"
        env["GIT_%s_EMAIL" % role] = "279121610+trimblemitch796-cell@users.noreply.github.com"
    return env


DEX_CHECKS = (
    "problems_from_dump",
    "sink_type_problems",
    "generation_result_problems",
    "generate_to_decode_problems",
    "generation_method_return_and_handler_problems",
    "strict_worker_sequence_problems",
    "native_generate_problems",
    "same_lambda_problems",
    "guarded_ctor_problems",
    "reflection_problems",
)


class JniExportPins(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="jni-pins-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def apk(self, fixture, entries=None):
        """Build an APK holding the named fixtures; entries maps APK paths to fixture names."""
        if entries is None:
            entries = {NATIVE_ENTRY: fixture}
        apk = self.tmp / (fixture + ".apk")
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr("classes.dex", b"dex\n035\0")
            for name, lib in entries.items():
                z.writestr(name, zlib.decompress(base64.b64decode(ELF_FIXTURES[lib])))
        return apk

    def run_main(self, apk):
        # Isolate the real native checks from the unrelated DEX dump and its checks.
        output = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(calls, "trusted_dexdump", return_value=("unused", None)))
            stack.enter_context(mock.patch.object(calls, "dexdump_text", return_value=""))
            for name in DEX_CHECKS:
                stack.enter_context(mock.patch.object(calls, name, return_value=[]))
            stack.enter_context(contextlib.redirect_stdout(output))
            code = calls.main(["--apk", str(apk)])
        return code, output.getvalue()

    def test_only_expected_jni_export_passes(self):
        apk = self.apk("honest")
        self.assertEqual(calls.native_jni_export_problems(apk), [])
        self.assertEqual(self.run_main(apk), (0, "GUARD-CALLS VERIFY OK\n"))

    def assert_rejected(self, fixture, symbols, entries=None, entry=NATIVE_ENTRY):
        apk = self.apk(fixture, entries)
        expected = ["%s exports Java_ symbols %s, expected only LocalEngine.generate" % (entry, symbols)]
        self.assert_problems(apk, expected)

    def assert_problems(self, apk, expected):
        self.assertEqual(calls.native_jni_export_problems(apk), expected)
        self.assertEqual(self.run_main(apk), (1, "".join("GUARD-CALLS VERIFY FAIL: " + e + "\n" for e in expected)))

    def test_extra_jni_export_fails(self):
        self.assert_rejected("extra", [EXPECTED, EXTRA])

    def test_zero_jni_exports_fails(self):
        self.assert_rejected("zero", [])

    def test_jni_overload_of_expected_name_fails(self):
        # J5: the expected name must match exactly, not as a prefix.
        self.assert_rejected("overload", [OVERLOAD])

    def test_expected_name_with_trailing_character_fails(self):
        # Pluto (1): a single export that extends the expected name is still not the expected name.
        self.assert_rejected("genx", [GENX])

    def test_other_package_with_same_method_suffix_fails(self):
        # J16: the expected name must match exactly, not as a suffix.
        self.assert_rejected("evilpkg", [EVIL_PKG])

    def test_weak_extra_jni_export_fails(self):
        # J10: a WEAK Java_ export counts, not only GLOBAL ones.
        self.assert_rejected("weak", [EXPECTED, WEAK_EXTRA])

    def test_bad_x86_64_library_beside_clean_arm64_fails(self):
        # J9 and J18: every libshai_local.so is checked, and arm64-v8a is written first.
        self.assert_rejected(
            "multi_abi", [EXPECTED, EXTRA],
            entries={NATIVE_ENTRY: "honest", X86_64_ENTRY: "x64extra"}, entry=X86_64_ENTRY,
        )

    def test_x86_64_only_bad_library_fails(self):
        # J18: x86_64 is a supported shaiAbi, so an x86_64-only APK is checked too.
        self.assert_rejected("x64extra", [EXPECTED, EXTRA], entries={X86_64_ENTRY: "x64extra"}, entry=X86_64_ENTRY)

    def test_32_bit_library_fails(self):
        # J14: a library that is not 64-bit ELF is rejected, not skipped.
        apk = self.apk("arm32extra", {ARM32_ENTRY: "arm32extra"})
        self.assert_problems(apk, ["%s is not a 64-bit ELF library" % ARM32_ENTRY])

    def test_undefined_jni_import_is_not_an_export(self):
        # An undefined (imported) Java_ symbol is not an export, so this library passes.
        apk = self.apk("undef")
        self.assertEqual(calls.native_jni_export_problems(apk), [])
        self.assertEqual(self.run_main(apk), (0, "GUARD-CALLS VERIFY OK\n"))

    def test_java_marker_not_at_start_is_not_a_jni_export(self):
        # Hope (a): only symbols that start with Java_ count, so hook_Java_x is ignored.
        apk = self.apk("infix")
        self.assertEqual(calls.native_jni_export_problems(apk), [])
        self.assertEqual(self.run_main(apk), (0, "GUARD-CALLS VERIFY OK\n"))

    def test_library_without_dynamic_symbol_table_fails(self):
        # Hope (c): a library with no .dynsym section is rejected, not treated as OK.
        apk = self.apk("nodynsym")
        self.assert_problems(apk, ["%s %s" % (NATIVE_ENTRY, NO_DYNSYM)])

    def test_truncated_library_is_not_accepted(self):
        # Hope (b): a truncated library raises instead of being reported as OK.
        apk = self.apk("trunc")
        with self.assertRaises(struct.error):
            calls.native_jni_export_problems(apk)
        with self.assertRaises(struct.error):
            self.run_main(apk)


class BaselineDirtyTreePins(unittest.TestCase):
    def git(self, repo, *args):
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True, capture_output=True, text=True, env=identity_env(),
        ).stdout

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="baseline-dirty-pins-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.trusted = self.tmp / "trusted"
        self.pr = self.tmp / "pr"
        self.trusted.mkdir()
        self.git(self.trusted, "init", "-q")
        manifest = "tools/gradle/guard-baseline.sha256"
        for rel in (manifest,) + tuple(baseline.REQUIRED):
            src = ROOT / rel
            if not src.is_file():
                src = ROOT / "tools/gradle/guard-baseline-fixtures" / pathlib.Path(rel).name
            dest = self.trusted / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        shutil.copyfile(ROOT / "tools/gradle/verify_guard_baseline.py",
                        self.trusted / "tools/gradle/verify_guard_baseline.py")
        self.git(self.trusted, "add", "-A")
        self.git(self.trusted, "-c", "commit.gpgsign=false", "commit", "-qm", "scratch")
        shutil.copytree(self.trusted, self.pr)
        self.assertEqual(self.git(self.pr, "status", "--porcelain"), "")
        self.assertEqual(baseline.problems(self.pr, self.trusted), [])
        clean = self.run_baseline()
        self.assertEqual((clean.returncode, clean.stdout), (0, "GUARD-BASELINE VERIFY OK\n"), clean.stderr)

    def run_baseline(self):
        return subprocess.run(
            [sys.executable, "-B", str(self.trusted / "tools/gradle/verify_guard_baseline.py"),
             "--pr", str(self.pr), "--trusted", str(self.trusted)],
            capture_output=True, text=True, timeout=60,
        )

    def assert_dirty_rejected(self, status):
        self.assertEqual(self.git(self.pr, "status", "--porcelain"), status)
        self.assertEqual(baseline.problems(self.pr, self.trusted), [DIRTY])
        result = self.run_baseline()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "GUARD-BASELINE VERIFY FAIL: " + DIRTY + "\n")

    def test_modified_tracked_voice_file_fails(self):
        path = self.pr / VOICE_FILE
        path.write_bytes(path.read_bytes() + b"\n// uncommitted change\n")
        self.assert_dirty_rejected(" M " + VOICE_FILE + "\n")

    def test_untracked_voice_file_fails(self):
        rel = "android-voice-research/app/src/main/cpp/untracked_input.cpp"
        (self.pr / rel).write_text("// untracked input\n", encoding="utf-8")
        self.assert_dirty_rejected("?? " + rel + "\n")

    def test_non_git_pr_directory_fails(self):
        # B9: if git status fails, the tree must not be treated as clean.
        nongit = self.tmp / "not-a-repo"
        nongit.mkdir()
        probe = subprocess.run(["git", "-C", str(nongit), "rev-parse", "--show-toplevel"],
                               capture_output=True, text=True, env=identity_env())
        self.assertNotEqual(probe.returncode, 0, "temp dir is inside a git repository")
        self.assertEqual(baseline.problems(nongit, self.trusted), [NO_STATUS])
        result = subprocess.run(
            [sys.executable, "-B", str(self.trusted / "tools/gradle/verify_guard_baseline.py"),
             "--pr", str(nongit), "--trusted", str(self.trusted)],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "GUARD-BASELINE VERIFY FAIL: " + NO_STATUS + "\n")

    def test_modified_tracked_file_outside_voice_tree_fails(self):
        # Pluto (2): the dirty check reads the whole working tree, not only android-voice-research.
        rel = "tools/gradle/verify_guard_baseline.py"
        path = self.pr / rel
        path.write_bytes(path.read_bytes() + b"\n# uncommitted change\n")
        self.assert_dirty_rejected(" M " + rel + "\n")

    def test_untracked_file_outside_voice_tree_fails(self):
        # Pluto (2): an untracked file at the top of the tree is refused too.
        rel = "untracked_outside_voice.txt"
        (self.pr / rel).write_text("untracked input\n", encoding="utf-8")
        self.assert_dirty_rejected("?? " + rel + "\n")


if __name__ == "__main__":
    unittest.main()
