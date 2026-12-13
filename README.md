# risc-v_buildroot-ci

[![CI](https://github.com/Daniel-levsky/risc-v_buildroot-ci/actions/workflows/ci.yml/badge.svg)](https://github.com/Daniel-levsky/risc-v_buildroot-ci/actions/workflows/ci.yml)
[![Jenkins pipeline](https://github.com/Daniel-levsky/risc-v_buildroot-ci/actions/workflows/jenkins.yml/badge.svg)](https://github.com/Daniel-levsky/risc-v_buildroot-ci/actions/workflows/jenkins.yml)
[![Grafana dashboard](https://github.com/Daniel-levsky/risc-v_buildroot-ci/actions/workflows/grafana.yml/badge.svg)](https://github.com/Daniel-levsky/risc-v_buildroot-ci/actions/workflows/grafana.yml)
![Buildroot 2026.02.3 LTS](https://img.shields.io/badge/Buildroot-2026.02.3_LTS-blue)
![Linux 6.18](https://img.shields.io/badge/Linux-6.18-blue)
![arch: riscv64 | aarch64](https://img.shields.io/badge/arch-riscv64_%7C_aarch64-green)

Сборка Embedded Linux под **RISC-V 64** (и **AArch64** в той же matrix-сборке) через **Buildroot**,
запуск в **QEMU** и автоматическая проверка на **PyTest + pexpect**. Каждый push собирается и тестируется в **GitHub Actions**
внутри одного и того же **Docker**-образа, что и локально; тот же процесс описан для **Jenkins**.

![Демо: загрузка riscv64 в QEMU (OpenSBI → U-Boot → Linux), свой модуль ядра, pcap-analyzer и прогон тестов](docs/demo.gif)

<sub>Запись настоящая: образы последнего зелёного прогона `main`, записывает workflow
[`demo.yml`](.github/workflows/demo.yml) (см. [Демо-запись](#демо-запись)). Паузы эмуляции сокращены, вывод не менялся.</sub>

**Что здесь есть**

- Цепочка загрузки как на реальной плате: **OpenSBI** (M-mode) → **U-Boot** (S-mode) → **Linux 6.18** → BusyBox init.
- Свой **модуль ядра** `rvci_chardev` (символьное устройство, `kfifo`, `poll`, `ioctl`) с тестами в QEMU,
  отладкой через **GDB** (gdbstub QEMU) и тестом **паники ядра** с автоматической перезагрузкой.
- Своё приложение на **C++17** (`pcap-analyzer`), кросс-компилируется пакетом Buildroot и проверяется на целевой системе.
- Больше 110 тестов: загрузка, сеть, **LTP**, **SSH**, модуль ядра, GDB, паника, выключение.
- **CI**: matrix riscv64/aarch64, кэш `dl/` и **ccache**, артефакты, сводка тестов, **метрики** сборки и загрузки
  со сравнением с `main` и историей в **Grafana**.

## Архитектура

```mermaid
flowchart TB
    push(["git push / PR"]) --> gha["GitHub Actions · ci.yml"]
    push -.-> jen["Jenkins · Jenkinsfile"]
    gha --> mk
    jen --> mk
    subgraph docker["Docker: Ubuntu 24.04, один образ локально и в CI"]
        direction LR
        mk["Makefile<br/>build · test · unit · metrics"] --> br["Buildroot 2026.02 LTS<br/>+ BR2_EXTERNAL"]
        src["drivers/rvci-chardev<br/>apps/pcap-analyzer"] --> br
        cache[("кэш dl/ и ccache")] <--> br
        br --> img[("OpenSBI · U-Boot<br/>Image · rootfs.ext2")]
        img --> qemu["QEMU -M virt<br/>riscv64 / aarch64"]
        py["pytest + pexpect"] -- "консоль · SSH · gdbstub" --> qemu
    end
    py --> rep[("junit.xml · boot.log · метрики")]
    rep --> sum["Сводка в PR, сравнение с main"]
    rep --> graf["PostgreSQL + Grafana: история"]
```

Вся логика сборки и тестов живёт в `Makefile` и Docker-образе, а CI-системы только вызывают
`make`. Поэтому локальный запуск, GitHub Actions и Jenkins дают один и тот же результат.

Что получается внутри образа (riscv64):

```mermaid
flowchart LR
    q["QEMU virt"] --> sbi["OpenSBI fw_jump<br/>M-mode, SBI"]
    sbi --> ub["U-Boot<br/>S-mode, booti /boot/Image"]
    ub --> k["Linux 6.18-rvci<br/>linux.fragment"]
    k --> init["BusyBox init<br/>getty, dropbear"]
    k --- mod["rvci_chardev.ko<br/>/dev/rvci"]
    init --- apps["pcap-analyzer · rvcictl<br/>tcpdump · LTP"]
```

## Быстрый старт

Нужны Linux (или WSL2), Docker, git и ~15 ГБ свободного места.

```sh
git clone --recurse-submodules https://github.com/Daniel-levsky/risc-v_buildroot-ci.git && cd risc-v_buildroot-ci
make docker-image && make docker-build   # первая сборка ~30–60 мин, дальше быстрее за счёт ccache
make docker-test                         # загрузка в QEMU и тесты, отчёт в reports/riscv64/
```

| Задача | Команда |
|---|---|
| Другая архитектура | `make docker-build docker-test RVCI_ARCH=aarch64` (образы в `output/aarch64/images`) |
| Загрузиться в систему руками | `make docker-shell`, затем `make run` (логин `root` без пароля, выход: `Ctrl-A`, затем `X`) |
| Только unit-тесты C++ (ASan/UBSan) | `make docker-unit` |
| Свои тесты по имени | `make docker-shell`, затем `python3 -m pytest tests -k module -v` |
| Записать демо | `make docker-demo` → `docs/demo.cast`, затем `agg docs/demo.cast docs/demo.gif` |
| Все цели | `make help` |

## Что внутри

| Путь | Назначение |
|---|---|
| `buildroot/` | Buildroot **2026.02.3** (LTS) как git submodule: версия зафиксирована, сборка воспроизводима |
| `external/` | Дерево `BR2_EXTERNAL`: свой defconfig, overlay, post-build скрипт, место для своих пакетов. Исходники Buildroot не правятся |
| `external/configs/rvci_riscv64_virt_defconfig` | Конфигурация на основе `qemu_riscv64_virt_defconfig` |
| `external/configs/rvci_aarch64_virt_defconfig` | То же для AArch64 (`qemu_aarch64_virt_defconfig`, Cortex-A53) |
| `external/board/common/` | Общие для обеих плат overlay и post-build скрипт |
| `docker/Dockerfile` | Сборочное и тестовое окружение (Ubuntu 24.04, зависимости Buildroot, QEMU, pytest) |
| `Makefile` | Единая точка входа: `build`, `test`, `run`, `docker-*`. CI вызывает только его |
| `scripts/build-metrics.py`, `scripts/metrics-report.py` | Метрики сборки и загрузки и сравнение с `main` |
| `grafana/`, `scripts/metrics-history.py` | История метрик: PostgreSQL + Grafana с готовым дашбордом |
| `scripts/run-qemu.sh` | Команда запуска QEMU для каждой архитектуры (по `board/qemu/<arch>-virt/readme.txt`) |
| `apps/pcap-analyzer/` | Свой анализатор PCAP на C++17 ([README](apps/pcap-analyzer/README.md)), собирается в образ как пакет Buildroot |
| `external/package/pcap-analyzer/` | Пакет Buildroot для него (`Config.in`, `.mk`, `cmake-package`) |
| `drivers/rvci-chardev/` | Свой модуль ядра: символьное устройство `/dev/rvci` и утилита `rvcictl` |
| `external/package/rvci-chardev/` | Пакет Buildroot для модуля (`kernel-module` + `generic-package`) |
| `tests/` | Тесты на PyTest + pexpect: загрузка, LTP, свой пакет на целевой системе, SSH, выключение |
| `tests/ltp/` | Список тестов LTP для прогона и список известных падений с причинами |
| `.github/workflows/ci.yml` | CI: build → test, кэши, артефакты |
| `Jenkinsfile` | Тот же процесс как declarative pipeline (Groovy) для Jenkins |
| `jenkins/` | Локальный Jenkins в Docker: плагины и настройка через Configuration as Code |
| `.github/workflows/jenkins.yml` | Проверка, что Jenkins-конфигурация реально работает: поднимает Jenkins и прогоняет пайплайн |
| `.github/workflows/grafana.yml` | Проверка дашборда: поднимает Grafana, грузит реальные метрики CI и выполняет запрос каждой панели |
| `scripts/record-demo.py`, `.github/workflows/demo.yml` | Запись демо для README: настоящая загрузка, команды и тесты в asciicast, затем GIF |

### Отличия от стандартного `qemu_riscv64_virt_defconfig`

- **Готовый тулчейн Bootlin** (`riscv64-lp64d glibc stable`) вместо сборки GCC: минус 20–30 минут на каждую чистую сборку.
- **ccache** для ускорения пересборки ядра в CI.
- **Нет сборки host-QEMU**: используется `qemu-system-riscv64` из Docker-образа.
- **Overlay и post-build скрипт** из `BR2_EXTERNAL`: в образ кладётся `/etc/rvci-release` с git SHA сборки, тест это проверяет.
- **Свой пакет `pcap-analyzer`** и **tcpdump**: анализатор кросс-компилируется под riscv64 и проверяется прямо в образе.
- **Свой модуль ядра `rvci_chardev`**, собирается вне дерева ядра против ядра образа.
- **SSH-сервер dropbear**, вход только по ключу (`rootfs-overlay/etc/default/dropbear`).
- **LTP (Linux Test Project)** без Open POSIX и realtime-наборов: только то, что реально запускается в CI.
- **U-Boot в S-mode** между OpenSBI и ядром: ядро грузится с ext2-раздела, а не подсовывается QEMU через `-kernel`.
- **Фрагменты конфигурации** вместо полных копий конфигов: `board/common/linux.fragment` для ядра (обе архитектуры)
  и `board/riscv64-virt/uboot.fragment` для U-Boot. Базовые конфиги остаются upstream, в репозитории только отличия.

## Как загружается система

```
QEMU (-M virt)
  └─ OpenSBI fw_jump.bin     M-mode: firmware, реализует SBI (таймер, IPI, консоль)
      └─ U-Boot u-boot.bin   S-mode: virtio scan, load virtio 0 /boot/Image, booti
          └─ Linux Image     S-mode: ядро (из rootfs), драйверы virtio-blk / virtio-net
              └─ /dev/vda    rootfs.ext2 ─► BusyBox init ─► getty ─► login:
```

QEMU кладёт OpenSBI как BIOS, а `u-boot.bin` по адресу, на который прыгает `fw_jump`.
OpenSBI настраивает машину, переключается в S-mode и передаёт управление U-Boot вместе с
Device Tree, который QEMU генерирует для машины `virt`. U-Boot (`qemu-riscv64_smode_defconfig`
+ `uboot.fragment`) находит virtio-диск, читает ядро `/boot/Image` прямо с ext2 и запускает его
командой `booti`, передавая тот же Device Tree. Так ядро обновляется вместе с rootfs, как на
реальной плате, а не живёт отдельно в командной строке QEMU.

На aarch64 ядро по-прежнему передаётся через `-kernel` (без загрузчика), это сознательно
оставлено как вторая, более простая схема.

Ядро обеих архитектур собирается с `linux.fragment`: `CONFIG_LOCALVERSION="-rvci"` и
`CONFIG_IKCONFIG_PROC=y`, так что итоговый конфиг доступен на целевой системе в `/proc/config.gz`.

## Тесты

`tests/test_boot.py` запускает QEMU один раз на сессию, ждёт `login:` и проверяет:

| Тест | Что проверяет |
|---|---|
| `test_boot_chain` | этапы загрузки в правильном порядке: для riscv64 OpenSBI → U-Boot → загрузка `/boot/Image` → ядро → init |
| `test_kernel_config_fragment` | фрагмент применился: `uname -r` с суффиксом `-rvci`, нужные опции в `/proc/config.gz` |
| `test_arch` | `uname -m` = `riscv64` / `aarch64` |
| `test_cpu_features` | riscv64: ISA начинается с `rv64imafd`; aarch64: ARMv8 с `fp` и `asimd` |
| `test_rootfs_and_metadata` | корень смонтирован с ext-раздела, в `/etc/rvci-release` из post-build верная архитектура |
| `test_network_up` | `eth0` получил `10.0.2.15` по DHCP (user-mode сеть QEMU) |
| `test_ping_gateway` | `ping 10.0.2.2` (шлюз QEMU) без потерь |
| `test_binary_is_cross_compiled` | `pcap-analyzer` установлен, ELF собран под целевую архитектуру (`e_machine` 0xf3 RISC-V / 0xb7 AArch64) |
| `test_sample_capture_statistics` | статистика по `sample.pcap` совпадает с ожидаемой |
| `test_live_capture_of_ping` | `tcpdump` ловит ICMP от `ping`, анализатор видит 6 пакетов и оба адреса |
| `test_rejects_non_pcap_file` | на не-pcap файле код выхода 2 и понятная ошибка |
| `test_ltp[<имя>]` | тесты LTP из `tests/ltp/syscalls-smoke`, каждый отдельным тестом (см. ниже) |
| `test_ssh_key_login` | вход по SSH с одноразовым ключом, команда выполняется на госте |
| `test_ssh_and_console_reach_the_same_system` | файл, записанный по SSH, виден из последовательной консоли |
| `test_ssh_exit_status_and_streams` | код выхода, stdout и stderr приходят раздельно и без искажений |
| `test_scp_round_trip` | 256 КБ случайных данных туда и обратно через `scp`, sha256 совпадает |
| `test_password_login_is_refused` | вход по паролю запрещён |
| `test_module_loads_and_creates_device` и ещё 7 в `test_kernel_module.py` | свой модуль ядра: загрузка, `/dev/rvci`, порядок данных, блокировки, poll, ioctl, параметр, выгрузка (см. ниже) |
| `test_breakpoint_in_module` | gdb через gdbstub QEMU останавливает гостя в `rvci_write()` модуля, проверяет аргумент, адрес возврата и отпускает (см. ниже) |
| `test_panic_reboots_and_system_comes_back` | в отдельном QEMU роняет ядро через SysRq, проверяет отчёт о панике со стеком, перезагрузку и повторную загрузку до `login:` (см. ниже) |
| `test_poweroff` | `poweroff` корректно гасит систему, QEMU завершается с кодом 0 |

На каждый шаг есть таймаут (`RVCI_BOOT_TIMEOUT`, `RVCI_CMD_TIMEOUT`), полный лог консоли
сохраняется в `reports/<arch>/boot.log`, отчёт — в `reports/<arch>/junit.xml`. Архитектура задаётся
опцией `pytest --arch` (Makefile передаёт `RVCI_ARCH`). В CI они публикуются как артефакты,
а сводка по тестам выводится на странице запуска.

## Модуль ядра rvci_chardev

`drivers/rvci-chardev/rvci_chardev.c` — символьное устройство `/dev/rvci` с FIFO в ядре (`kfifo`).
Все, кто открыл устройство, работают с одной очередью, как с именованным каналом:

| Операция | Поведение |
|---|---|
| `write()` | дописывает в FIFO; при заполненном FIFO засыпает до появления места, с `O_NONBLOCK` возвращает `EAGAIN` |
| `read()` | забирает данные по порядку; при пустом FIFO засыпает до записи, с `O_NONBLOCK` возвращает `EAGAIN` |
| `poll()` | `POLLIN`, если есть данные, `POLLOUT`, если есть место |
| `ioctl(RVCI_IOC_GET_STATS)` | размер, занятость, счётчики байт и вызовов (`struct rvci_stats` в `rvci_chardev.h`) |
| `ioctl(RVCI_IOC_RESET)` | очищает FIFO и счётчики, будит ждущих писателей |
| `bufsize=` | размер FIFO при загрузке, 2 байта–1 МБ, округляется вверх до степени двойки |

- Устройство регистрируется как `miscdevice`: младший номер выдаётся динамически, узел `/dev/rvci`
  создаёт devtmpfs.
- Доступ к FIFO и счётчикам защищён мьютексом. Ожидание идёт без захваченного мьютекса
  (`wait_event_interruptible`), после пробуждения условие проверяется снова под мьютексом.
- `ioctl` использует только поля фиксированного размера, поэтому `compat_ptr_ioctl` подходит
  32-битным программам на 64-битном ядре.
- Пакет Buildroot собирает модуль инфраструктурой `kernel-module` против только что собранного
  ядра, а `rvcictl` — кросс-компилятором. Ядро получает `CONFIG_MODULE_UNLOAD` из `linux.fragment`.

`rvcictl stats|reset|poll|nb-read|fill` даёт тестам то, чего нет в shell: `ioctl`, `poll` и `O_NONBLOCK`.
Локально модуль собирается и против ядра хоста: `make -C drivers/rvci-chardev`.

### Отладка модуля через GDB

У QEMU есть gdbstub: gdb подключается к виртуальной машине как к JTAG-отладчику и видит её
процессоры. `scripts/run-qemu.sh` включает его переменной `RVCI_GDB_PORT`.

```sh
RVCI_GDB_PORT=1234 make run                    # в госте: modprobe rvci_chardev
cat /sys/module/rvci_chardev/sections/.text    # в госте: адрес, куда загружен код модуля
gdb-multiarch -ex 'target remote :1234' \
    -ex 'add-symbol-file output/riscv64/images/rvci_chardev.ko.debug 0x<адрес .text>' \
    -ex 'break rvci_write' -ex continue        # и в госте: echo hi > /dev/rvci
```

- На целевую систему ставится модуль без отладочной информации (`INSTALL_MOD_STRIP`), а копия
  из каталога сборки с DWARF кладётся в `images/rvci_chardev.ko.debug`. Модуль собирается с `-g`
  (`Kbuild`), даже если само ядро собрано без `CONFIG_DEBUG_INFO`: так не растут время сборки и
  размер ядра.
- Адреса секций модуля разные при каждой загрузке, поэтому `add-symbol-file` получает их из
  `/sys/module/rvci_chardev/sections/` (то же делает скрипт ядра `lx-symbols`).
- `test_gdb.py` делает это автоматически. Он ставит точку останова на первую инструкцию
  `rvci_write()` и проверяет:
  - третий аргумент (`count`) по соглашению о вызовах лежит в `a2` (RISC-V) или `x2` (AArch64);
  - адрес возврата в `ra` или `x30` указывает внутрь `vfs_write()` по `/proc/kallsyms`;
  - после `detach` гость продолжает работу, а запись доходит до FIFO.

### Паника ядра

Устройство без присмотра не должно зависать после паники. `kernel.panic=N` велит ядру
перезагрузить машину через N секунд, и система должна сама подняться обратно.
`test_panic.py` проверяет это в отдельном экземпляре QEMU, чтобы не ронять общий для тестов:

1. загрузка, `echo 1 > /proc/sys/kernel/panic`;
2. `echo c > /proc/sysrq-trigger` (`CONFIG_MAGIC_SYSRQ` в `linux.fragment`) вызывает `panic()`;
3. в консоли есть `Kernel panic - not syncing`, стек вызовов с именами функций через
   `__handle_sysrq` и `Rebooting in 1 seconds`;
4. загрузка начинается заново с первого этапа (OpenSBI на riscv64, ядро на aarch64) и
   доходит до `login:`; в новом ядре `kernel.panic` снова 0, а uptime маленький.

Почему в стеке не видно `sysrq_handle_crash`: она заканчивается вызовом `panic()`, из которого
не возвращаются, и компилятор ничего не ставит после этого вызова. Сохранённый адрес возврата
указывает за конец функции, и на riscv64 стек показывает вместо неё следующий символ
(`sysrq_reset_seq_param_set+0x0`). Так выглядят все вызовы `noreturn`-функций в стеке.

Сброс идёт штатным путём: на riscv64 ядро просит OpenSBI через SBI SRST, на aarch64 —
прошивку через PSCI `SYSTEM_RESET`, и QEMU перезапускает машину. Полный лог в `reports/<arch>/panic.log`.

## LTP

[Linux Test Project](https://linux-test-project.readthedocs.io/) — стандартный набор тестов ядра
и системных вызовов. Пакет `ltp-testsuite` из Buildroot ставится в `/usr/lib/ltp-testsuite`.

Полный `runtest/syscalls` (~1500 тестов) под эмуляцией TCG идёт часами, поэтому в CI гоняется
`tests/ltp/syscalls-smoke`: ~90 тестов на файловый ввод-вывод, метаданные ФС, процессы, сигналы,
память, время, IPC, epoll/futex и сокеты. Формат тот же, что у `runtest` в LTP, так что любую
строку оттуда можно просто добавить в список, а `RVCI_LTP_RUNTEST=<файл>` подставляет другой список.

`tests/test_ltp.py` превращает каждую строку в отдельный pytest-тест и разбирает код выхода LTP:

| Код | LTP | В отчёте |
|---|---|---|
| 0 | `TPASS` | passed |
| 32 | `TCONF`: тест неприменим (нет опции ядра, функции) | skipped, с причиной из вывода |
| 1, 2, 4 и их комбинации | `TFAIL`, `TBROK`, `TWARN` | failed, с хвостом лога теста |

Известные падения (например, из-за эмулятора) перечисляются в `tests/ltp/known-failures` с причиной
и попадают в отчёт как xfail: прогон остаётся зелёным, но падение не прячется. Таймауты самого LTP
умножены (`LTP_TIMEOUT_MUL=10`), потому что TCG в разы медленнее железа.

Сейчас в списке один тест: `nanosleep01`. Он проверяет, что `nanosleep()` на 100 мс опаздывает
не больше чем на 0,54 мс. Под TCG на общих раннерах GitHub опоздание около 0,6 мс: прерывание
таймера гостя замечается только на границе блока трансляции, а поток QEMU делит процессор с
другими. Тест продолжает выполняться; если он пройдёт, в отчёте будет XPASS.

Тесты файловых систем (`chdir01`, `fsync01`, `rename01` и др.) создают образ диска ~300 МБ в `/tmp`
(tmpfs), подключают его как loop-устройство и форматируют `mkfs.ext2/3/4`. Поэтому у гостя 1 ГБ RAM,
в ядре включён `CONFIG_BLK_DEV_LOOP` (через `linux.fragment`), а в образе есть `e2fsprogs`.

## SSH

В образе стоит dropbear с запретом входа по паролю (`-s -g`). QEMU в user-mode сети пробрасывает
порт хоста `127.0.0.1:$RVCI_SSH_PORT` на 22 порт гостя. Тесты берут свободный порт, генерируют
новую пару ключей ed25519, кладут публичный ключ в `/root/.ssh/authorized_keys` через
последовательную консоль и дальше работают по SSH. Приватный ключ живёт только во временном
каталоге pytest, в репозитории и образе ключей нет.

Консоль и SSH проверяются оба, потому что это два разных пути: консоль нужна, когда система
не загрузилась или упала сеть, SSH — для всего остального (деплой, сбор логов, удалённый запуск).

Вручную: `RVCI_SSH_PORT=2222 make run`, затем в консоли гостя добавить свой ключ и
`ssh -p 2222 root@127.0.0.1`. `scp` нужен с флагом `-O`: OpenSSH 9 по умолчанию ходит по SFTP,
а у dropbear есть только классический протокол SCP.

## CI

- **unit**: собирает `pcap-analyzer` на хосте с ASan/UBSan и прогоняет unit-тесты (`make unit`).
- **build** (matrix: riscv64, aarch64): собирает Docker-образ (слои кэшируются в GitHub Actions cache),
  восстанавливает кэши `dl/` и `ccache` своей архитектуры, запускает `make docker-build`, публикует
  `Image`, `rootfs.ext2` и для riscv64 `fw_jump.bin/.elf` и `u-boot.bin`.
- **test** (matrix): скачивает образы своей архитектуры, запускает `make docker-test`, публикует `junit.xml` и `boot.log`.
- **metrics**: сводит метрики сборки и загрузки и сравнивает их с последним зелёным прогоном main (см. ниже).

Сборки архитектур идут параллельно и независимо (`fail-fast: false`): падение одной не прячет результат другой.
Переменная называется `RVCI_ARCH`, а не `ARCH`, потому что `ARCH=` из командной строки make
передался бы в Buildroot и сборку ядра и сломал бы их собственное значение.

Логика сборки живёт в репозитории (Makefile + Docker), CI её только вызывает. Поэтому локальный
запуск и CI дают одинаковый результат, а перенос на Jenkins или GitLab CI сводится к новой обёртке.

## Метрики

Каждый прогон CI собирает метрики и сравнивает их с последним зелёным прогоном `main`.
Таблица выводится на странице запуска, рост сверх порога становится предупреждением (`::warning::`).

| Метрика | Откуда | Порог |
|---|---|---|
| Время сборки и топ пакетов по времени | `build/build-time.log`, который пишет сам Buildroot | без порога: зависит от попаданий в кэш |
| Размер содержимого rootfs и топ пакетов по размеру | `make graph-size` (Buildroot) | +5% |
| Размер ядра `Image` | `images/` | +5% |
| Время от старта QEMU до `login:` и время каждого этапа (OpenSBI, U-Boot, ядро, init) | `tests/conftest.py` засекает маркеры этапов в консоли | +25% |
| Число пройденных тестов | `junit.xml` | падение тестов и так валит CI |

- `make metrics` (после `make build`): `graph-build` и `graph-size` Buildroot строят PNG-графики в
  `output/<arch>/graphs/`, `scripts/build-metrics.py` пишет `reports/<arch>/build-metrics.json`.
- Тесты пишут `reports/<arch>/boot-metrics.json`.
- Джоб `metrics` берёт артефакт `metrics` последнего зелёного прогона `main` как базу
  (`gh run download`), сравнивает (`scripts/metrics-report.py`) и публикует новый артефакт `metrics`,
  который станет базой для следующих прогонов. Для этого сравнения отдельный сервер не нужен.

Предупреждения не валят сборку: время под TCG шумит, а рост образа бывает ожидаемым (новый пакет).
Их задача — чтобы такое изменение было замечено в PR, а не через месяц.

### История в Grafana

Сравнение в PR видит только два прогона. Чтобы видеть тренд (как росли образ и время загрузки
от коммита к коммиту), метрики всех прогонов `main` складываются в PostgreSQL и
показываются в Grafana. Красные прогоны тоже попадают в историю, если сборка прошла: так видно,
как часто и на чём падают тесты.

```sh
make grafana-up        # PostgreSQL + Grafana на http://localhost:3000, дашборд открывается без логина
make grafana-load      # скачать артефакты metrics последних 30 прогонов main (нужен gh) и загрузить в базу
make grafana-down
```

На дашборде: последние значения по каждой архитектуре, графики времени загрузки, времени сборки,
размеров rootfs и ядра и числа тестов по прогонам, временная шкала этапов загрузки последнего
прогона, самые большие и самые долгие в сборке пакеты и таблица прогонов со ссылкой на коммит.

- Всё поднимается из файлов: источник данных и дашборд описаны в `grafana/provisioning/` и
  `grafana/dashboards/rvci-metrics.json` (provisioning), руками в интерфейсе ничего не настраивается.
- `scripts/metrics-history.py fetch` скачивает артефакты через `gh run download`,
  `scripts/metrics-history.py sql` превращает их в SQL. Таблицы: `runs` (сводка по прогону и
  архитектуре, коммит, итог прогона), `boot_stages` (время этапов загрузки), `packages` (топ пакетов по размеру и времени сборки).
- Загрузка идемпотентна (`ON CONFLICT DO NOTHING`): повторный `make grafana-load` добавляет только
  новые прогоны, а уже загруженные остаются в базе и после того, как артефакты истекут (90 дней).
- Встроенный источник PostgreSQL выбран вместо Prometheus: метрики здесь появляются раз в прогон CI,
  а не непрерывно, и их удобно держать таблицей с привязкой к коммиту.
- Workflow `grafana.yml` поднимает этот же стек в GitHub Actions, загружает реальные метрики
  и через API Grafana выполняет запрос каждой панели (`scripts/grafana-check.py`): ошибка в SQL,
  неверный uid источника или пустая база валят проверку.

## Jenkins

Тот же процесс в Jenkins: `Jenkinsfile` (declarative pipeline) собирает образ из `docker/Dockerfile`
и внутри него выполняет `make unit`, `make build` и `make test`; архитектура выбирается параметром `RVCI_ARCH`, затем публикует JUnit-отчёт и образы.

```sh
make jenkins-up        # Jenkins на http://localhost:8080, логин admin / admin
                       # джоб risc-v_buildroot-ci уже создан, нажми "Build Now"
make jenkins-down
```

- Jenkins полностью настраивается кодом: плагины в `jenkins/plugins.txt`, пользователь и джоб
  в `jenkins/casc/jenkins.yaml` (Configuration as Code + Job DSL). Мастер первоначальной настройки отключён.
- Сборка идёт в соседнем контейнере через Docker сокет хоста. Каталог Jenkins подключён по
  одинаковому пути на хосте и в контейнере, поэтому пути к workspace совпадают.
- Кэши `dl/` и ccache лежат в именованном томе `rvci-cache` и переживают перезапуски.
- Workflow `jenkins.yml` поднимает этот Jenkins в GitHub Actions и запускает пайплайн через REST API
  (`scripts/jenkins-run-job.sh`): так проверяется, что Jenkins-часть рабочая, а не просто лежит в репозитории.

## Демо-запись

GIF в начале README не снят с экрана руками, а записывается так же, как идут тесты.
`scripts/record-demo.py` запускает QEMU через pexpect, ждёт `login:`, печатает команды в
последовательную консоль посимвольно и пишет всё, что выводит гость, в файл
[asciicast v2](https://docs.asciinema.org/manual/asciicast/v2/) (`docs/demo.cast`). Затем
так же запускает `pytest` на тестах загрузки и модуля ядра. [agg](https://github.com/asciinema/agg)
превращает запись в `docs/demo.gif`.

- Паузы дольше 0,8 с (эмуляция TCG, ожидание загрузки) в записи сокращаются, сам вывод не меняется.
  Вводится только строка хоста `$ make run`, всё остальное — реальный вывод системы.
- Workflow `demo.yml` (запуск вручную: Actions → Demo GIF → Run workflow, или при изменении
  рекордера в ветке) берёт образы последнего зелёного прогона `main`, записывает демо в том же
  Docker-образе и коммитит GIF в ветку, на которой запущен. В `main` он ничего не пушит.
- `.cast` лежит рядом с GIF: его можно проиграть в терминале (`asciinema play docs/demo.cast`),
  текст в нём выделяется и копируется.

Локально: `make docker-demo` (нужны собранные образы), затем `agg docs/demo.cast docs/demo.gif`.

## Изменить конфигурацию

```sh
make docker-shell
make menuconfig        # или linux-menuconfig через: make -C buildroot O=$PWD/output linux-menuconfig
make savedefconfig     # сохраняет изменения обратно в external/configs/
```
