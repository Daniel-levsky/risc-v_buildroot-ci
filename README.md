# risc-v_buildroot-ci

[![CI](https://github.com/Daniel-levsky/risc-v_buildroot-ci/actions/workflows/ci.yml/badge.svg)](https://github.com/Daniel-levsky/risc-v_buildroot-ci/actions/workflows/ci.yml)

Сборка Embedded Linux под **RISC-V 64** через **Buildroot**, запуск в **QEMU** и автоматическая
проверка загрузки на **PyTest + pexpect**. Каждый push собирается и тестируется в **GitHub Actions**
внутри одного и того же **Docker**-образа, что и локально.

```
 git push ─► GitHub Actions
              ├─ build: Docker-образ ─► make build ─► Image, fw_jump.bin, rootfs.ext2
              │         (кэш dl/ и ccache)
              └─ test:  make test ─► QEMU riscv64 virt ─► pytest ─► junit.xml, boot.log
```

## Быстрый старт (3 команды)

Нужны Linux (или WSL2), Docker, git и ~15 ГБ свободного места.

```sh
git clone --recurse-submodules https://github.com/Daniel-levsky/risc-v_buildroot-ci.git && cd risc-v_buildroot-ci
make docker-image && make docker-build   # первая сборка ~30–60 мин, дальше быстрее за счёт ccache
make docker-test                         # загрузка в QEMU и тесты, отчёт в reports/
```

Интерактивно загрузиться в систему: `make docker-shell`, затем `make run`
(логин `root` без пароля, выход из QEMU: `Ctrl-A`, затем `X`).

## Что внутри

| Путь | Назначение |
|---|---|
| `buildroot/` | Buildroot **2026.02.3** (LTS) как git submodule: версия зафиксирована, сборка воспроизводима |
| `external/` | Дерево `BR2_EXTERNAL`: свой defconfig, overlay, post-build скрипт, место для своих пакетов. Исходники Buildroot не правятся |
| `external/configs/rvci_riscv64_virt_defconfig` | Конфигурация на основе `qemu_riscv64_virt_defconfig` |
| `docker/Dockerfile` | Сборочное и тестовое окружение (Ubuntu 24.04, зависимости Buildroot, QEMU, pytest) |
| `Makefile` | Единая точка входа: `build`, `test`, `run`, `docker-*`. CI вызывает только его |
| `scripts/run-qemu.sh` | Команда запуска QEMU (по `board/qemu/riscv64-virt/readme.txt`) |
| `apps/pcap-analyzer/` | Свой анализатор PCAP на C++17 ([README](apps/pcap-analyzer/README.md)), собирается в образ как пакет Buildroot |
| `external/package/pcap-analyzer/` | Пакет Buildroot для него (`Config.in`, `.mk`, `cmake-package`) |
| `tests/` | Тесты на PyTest + pexpect: загрузка, свой пакет на целевой системе, выключение |
| `.github/workflows/ci.yml` | CI: build → test, кэши, артефакты |
| `Jenkinsfile` | Тот же процесс как declarative pipeline (Groovy) для Jenkins |
| `jenkins/` | Локальный Jenkins в Docker: плагины и настройка через Configuration as Code |
| `.github/workflows/jenkins.yml` | Проверка, что Jenkins-конфигурация реально работает: поднимает Jenkins и прогоняет пайплайн |

### Отличия от стандартного `qemu_riscv64_virt_defconfig`

- **Готовый тулчейн Bootlin** (`riscv64-lp64d glibc stable`) вместо сборки GCC: минус 20–30 минут на каждую чистую сборку.
- **ccache** для ускорения пересборки ядра в CI.
- **Нет сборки host-QEMU**: используется `qemu-system-riscv64` из Docker-образа.
- **Overlay и post-build скрипт** из `BR2_EXTERNAL`: в образ кладётся `/etc/rvci-release` с git SHA сборки, тест это проверяет.
- **Свой пакет `pcap-analyzer`** и **tcpdump**: анализатор кросс-компилируется под riscv64 и проверяется прямо в образе.

## Как загружается система

```
QEMU (-M virt)
  └─ OpenSBI fw_jump.bin   M-mode: firmware, реализует SBI (таймер, IPI, консоль)
      └─ Linux Image       S-mode: ядро, драйверы virtio-blk / virtio-net
          └─ /dev/vda      rootfs.ext2 ─► BusyBox init ─► getty ─► login:
```

QEMU кладёт OpenSBI как BIOS и ядро по адресу, на который прыгает `fw_jump`.
OpenSBI настраивает машину, переключается в S-mode и передаёт управление ядру вместе с
Device Tree, который QEMU генерирует для машины `virt`.

## Тесты

`tests/test_boot.py` запускает QEMU один раз на сессию, ждёт `login:` и проверяет:

| Тест | Что проверяет |
|---|---|
| `test_boot_chain` | в логе есть баннер OpenSBI, старт ядра и запуск init |
| `test_arch` | `uname -m` = `riscv64` |
| `test_cpu_isa` | ISA в `/proc/cpuinfo` начинается с `rv64imafd` |
| `test_rootfs_and_metadata` | корень смонтирован с ext-раздела, есть `/etc/rvci-release` из post-build |
| `test_network_up` | `eth0` получил `10.0.2.15` по DHCP (user-mode сеть QEMU) |
| `test_ping_gateway` | `ping 10.0.2.2` (шлюз QEMU) без потерь |
| `test_binary_is_riscv64` | `pcap-analyzer` установлен, ELF собран под RISC-V (`e_machine = 0xf3`) |
| `test_sample_capture_statistics` | статистика по `sample.pcap` совпадает с ожидаемой |
| `test_live_capture_of_ping` | `tcpdump` ловит ICMP от `ping`, анализатор видит 6 пакетов и оба адреса |
| `test_rejects_non_pcap_file` | на не-pcap файле код выхода 2 и понятная ошибка |
| `test_poweroff` | `poweroff` корректно гасит систему, QEMU завершается с кодом 0 |

На каждый шаг есть таймаут (`RVCI_BOOT_TIMEOUT`, `RVCI_CMD_TIMEOUT`), полный лог консоли
сохраняется в `reports/boot.log`, отчёт — в `reports/junit.xml`. В CI они публикуются как артефакты,
а сводка по тестам выводится на странице запуска.

## CI

- **unit**: собирает `pcap-analyzer` на хосте с ASan/UBSan и прогоняет unit-тесты (`make unit`).
- **build**: собирает Docker-образ (слои кэшируются в GitHub Actions cache), восстанавливает
  кэши `dl/` (исходники) и `ccache`, запускает `make docker-build`, публикует `Image`,
  `fw_jump.bin/.elf`, `rootfs.ext2`.
- **test**: скачивает образы из build, запускает `make docker-test`, публикует `junit.xml` и `boot.log`.

Логика сборки живёт в репозитории (Makefile + Docker), CI её только вызывает. Поэтому локальный
запуск и CI дают одинаковый результат, а перенос на Jenkins или GitLab CI сводится к новой обёртке.

## Jenkins

Тот же процесс в Jenkins: `Jenkinsfile` (declarative pipeline) собирает образ из `docker/Dockerfile`
и внутри него выполняет `make unit`, `make build` и `make test`, затем публикует JUnit-отчёт и образы.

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

## Изменить конфигурацию

```sh
make docker-shell
make menuconfig        # или linux-menuconfig через: make -C buildroot O=$PWD/output linux-menuconfig
make savedefconfig     # сохраняет изменения обратно в external/configs/
```

## Планы

- Фрагменты конфигурации ядра, U-Boot в цепочке загрузки
- Matrix-сборка riscv64 + aarch64
