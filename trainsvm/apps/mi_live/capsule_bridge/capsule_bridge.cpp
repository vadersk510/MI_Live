/* capsule_bridge: reads the Neiry headphones with Neiry's Capsule library and sends the raw EEG to MI Live
 * (TCP, same protocol as tools/eeg_bridge.py and milive/netstream.py: "EEG4", then uint32 n + n*4 float32,
 * channels A1, C3, C4, A2 in microvolts, 250 samples/s). 2026-11-02.
 *
 * C++ (Neiry's headers are C++). Built for Linux x86_64 (Neiry ships libCapsuleClient.so only for x86_64). On the Jetson (ARM64) it runs under
 * the box64 emulator:   box64 ./capsule_bridge            (see install_box64.sh, run_headset.sh)
 * Options: --type headphones|any|sinwave|noise  --serial <S>  --host 127.0.0.1  --port 5006  --search 15  --seconds N
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <stdint.h>
#include <stdbool.h>
#include <math.h>
#include <signal.h>
#include <time.h>
#include <unistd.h>
#include <pthread.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
#include "CDeviceLocator.h"
#include "CDevice.h"
#include "CDeviceInfo.h"
#include "CDeviceInfoList.h"
#include "CEEGTimedData.h"
#include "CError.h"

#define TARGET_FS 250.0f
static volatile sig_atomic_t g_stop = 0;
static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static clCDeviceLocator g_locator = NULL;
static clCDevice g_device = NULL;
static char g_serial[256] = "", g_want_serial[256] = "";
static volatile int g_found = 0, g_list_done = 0, g_connected = 0, g_started = 0, g_lost = 0, g_was_connected = 0;
static int g_reconnects = 0; static volatile int g_ever_sent = 0;
static volatile double g_last_data = 0;
static double g_test_freeze = 0, g_t0 = 0;
static int g_map[4] = {0, 1, 2, 3};          /* source channel for A1, C3, C4, A2 */
static int g_nch = 0, g_decim = 1;
static double g_amp_ss[4] = {0}, g_amp_prev[4] = {0}; static long g_amp_n = 0;   /* signal size for the log */
static double g_cal[4][128]; static int g_cal_n = 0;   /* first raw samples, to find the units */
static double g_scale = 0.0;                 /* 0 = decide from the first data (volts -> x1e6) */
static float g_acc[4]; static int g_acc_n = 0;
static long g_sent = 0, g_rx = 0;
static int g_sock = -1; static time_t g_next_try = 0;
static const char *g_host = "127.0.0.1"; static int g_port = 5006;

static void on_sig(int s) { (void)s; g_stop = 1; }
static const char *clock_str(void) {                            /* wall-clock time for the log */
    static char b[16]; time_t t = time(NULL); strftime(b, sizeof b, "%H:%M:%S", localtime(&t)); return b;
}
static double now_s(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }

static int net_connect(void) {
    if (g_sock >= 0) return 1;
    if (time(NULL) < g_next_try) return 0;
    g_next_try = time(NULL) + 2;
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (s < 0) return 0;
    struct sockaddr_in a; memset(&a, 0, sizeof a);
    a.sin_family = AF_INET; a.sin_port = htons((uint16_t)g_port);
    if (inet_pton(AF_INET, g_host, &a.sin_addr) != 1 || connect(s, (struct sockaddr *)&a, sizeof a) != 0) { close(s); return 0; }
    int one = 1; setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
    if (send(s, "EEG4", 4, MSG_NOSIGNAL) != 4) { close(s); return 0; }
    g_sock = s;
    fprintf(stderr, "[bridge] connected to MI Live at %s:%d\n", g_host, g_port);
    return 1;
}

static void net_send(const float *rows, uint32_t n) {         /* rows: n x 4 */
    if (n == 0 || !net_connect()) return;
    uint32_t hdr = n;                                           /* x86_64 and aarch64 are little-endian */
    if (send(g_sock, &hdr, 4, MSG_NOSIGNAL) != 4 ||
        send(g_sock, rows, (size_t)n * 16, MSG_NOSIGNAL) != (ssize_t)((size_t)n * 16)) {
        fprintf(stderr, "[bridge] MI Live connection closed; retrying\n");
        close(g_sock); g_sock = -1; return;
    }
    g_sent += n; if (n) g_ever_sent = 1;
}

static int find_ch(clCDevice_ChannelNames names, int count, const char *want) {
    for (int i = 0; i < count; i++) {
        const char *nm = clCDevice_ChannelNames_GetChannelNameByIndex(names, i, NULL);
        if (nm && strcasecmp(nm, want) == 0) return i;
    }
    for (int i = 0; i < count; i++) {
        const char *nm = clCDevice_ChannelNames_GetChannelNameByIndex(names, i, NULL);
        if (nm && strcasestr(nm, want)) return i;
    }
    return -1;
}

static void on_eeg(clCDevice dev, clCEEGTimedData eeg) noexcept {
    (void)dev;
    if (g_test_freeze > 0 && now_s() - g_t0 > g_test_freeze && now_s() - g_t0 < g_test_freeze + 8) return;  /* test */
    int ns = clCEEGTimedData_GetSamplesCount(eeg, NULL), nc = clCEEGTimedData_GetChannelsCount(eeg, NULL);
    if (ns <= 0 || nc <= 0) return;
    if (g_scale == 0.0 && getenv("CAPSULE_SCALE")) g_scale = atof(getenv("CAPSULE_SCALE"));
    if (g_scale == 0.0) {             /* units? collect ~100 raw samples, look at the sample-to-sample change */
        for (int i = 0; i < ns && g_cal_n < 128; i++, g_cal_n++)
            for (int j = 0; j < 4; j++) { int src = g_map[j] < nc ? g_map[j] : (j < nc ? j : nc - 1);
                g_cal[j][g_cal_n] = clCEEGTimedData_GetRawValue(eeg, src, i, NULL); }
        if (g_cal_n < 100) return;                              /* not enough yet (drops < 0.5 s) */
        double d[4], m = 0;
        for (int j = 0; j < 4; j++) { double ss = 0; for (int i = 1; i < g_cal_n; i++) { double x = g_cal[j][i] - g_cal[j][i - 1]; ss += x * x; }
            d[j] = sqrt(ss / (g_cal_n - 1)); m += fabs(g_cal[j][0]); }
        double a[4]; memcpy(a, d, sizeof a);                    /* median of the 4 channels */
        for (int i = 0; i < 4; i++) for (int k = i + 1; k < 4; k++) if (a[k] < a[i]) { double t = a[i]; a[i] = a[k]; a[k] = t; }
        double med = 0.5 * (a[1] + a[2]);
        const char *u;
        if (med <= 0)        { g_scale = 1.0; u = "flat (all zero?)"; }
        else if (med < 2e-3) { g_scale = 1e6; u = "volts"; }
        else if (med < 0.3)  { g_scale = 1e3; u = "millivolts"; }
        else                 { g_scale = 1.0; u = "microvolts"; }
        fprintf(stderr, "[bridge] raw values look like %s (change per sample %g, level %g) -> x%g to microvolts"
                        " (override: CAPSULE_SCALE=...)\n", u, med, m / 4, g_scale);
        g_cal_n = 0;
    }
    float *rows = (float *)malloc(sizeof(float) * 4 * (size_t)ns);
    uint32_t n = 0;
    pthread_mutex_lock(&g_lock);
    for (int i = 0; i < ns; i++) {
        for (int j = 0; j < 4; j++) {
            int src = g_map[j] < nc ? g_map[j] : (j < nc ? j : nc - 1);
            g_acc[j] += (float)(clCEEGTimedData_GetRawValue(eeg, src, i, NULL) * g_scale);
        }
        if (++g_acc_n >= g_decim) {                             /* average g_decim samples -> 250 Hz */
            for (int j = 0; j < 4; j++) { rows[4 * n + j] = g_acc[j] / g_acc_n; g_acc[j] = 0;
                double dx = rows[4 * n + j] - g_amp_prev[j]; g_amp_prev[j] = rows[4 * n + j]; g_amp_ss[j] += dx * dx; }
            g_amp_n++;
            g_acc_n = 0; n++;
        }
    }
    g_rx += ns;
    g_last_data = now_s();
    net_send(rows, n);
    pthread_mutex_unlock(&g_lock);
    free(rows);
}

static void on_conn(clCDevice dev, clCDevice_ConnectionStatus st) noexcept {
    if (dev != g_device) return;                                /* event from an old, released connection */
    if (st != clCDevice_ConnectionState_Connected) {
        fprintf(stderr, "[bridge] %s headphones %s\n", clock_str(), st == clCDevice_ConnectionState_Disconnected ? "DISCONNECTED" : "connection not supported");
        g_connected = 0; g_started = 0;
        if (!g_stop) g_lost = 1;                                /* main loop reconnects */
        return;
    }
    g_connected = 1; g_was_connected = 1;
    float fs = clCDevice_GetEEGSampleRate(dev, NULL);
    clCDevice_ChannelNames names = clCDevice_GetChannelNames(dev, NULL);
    g_nch = clCDevice_ChannelNames_GetChannelsCount(names, NULL);
    fprintf(stderr, "[bridge] CONNECTED: %d EEG channels at %.1f Hz:", g_nch, fs);
    for (int i = 0; i < g_nch; i++) fprintf(stderr, " [%d]%s", i, clCDevice_ChannelNames_GetChannelNameByIndex(names, i, NULL));
    fprintf(stderr, "\n");
    const char *want[4] = {"A1", "C3", "C4", "A2"};
    int all = 1, m[4];
    for (int j = 0; j < 4; j++) { m[j] = find_ch(names, g_nch, want[j]); if (m[j] < 0) all = 0; }
    if (all) memcpy(g_map, m, sizeof m);
    fprintf(stderr, "[bridge] sent to MI Live as A1,C3,C4,A2 = channels %d,%d,%d,%d%s\n", g_map[0], g_map[1], g_map[2], g_map[3],
            all ? "" : "  (names not found: device order used - check the signal check)");
    g_decim = 1;
    if (fs > TARGET_FS * 1.5f) { g_decim = (int)lroundf(fs / TARGET_FS); }
    if (fabsf(fs / g_decim - TARGET_FS) > 5.0f)
        fprintf(stderr, "[bridge] WARNING: %.1f Hz cannot be brought to 250 Hz exactly; MI Live assumes 250 Hz\n", fs);
    else if (g_decim > 1) fprintf(stderr, "[bridge] %.0f Hz -> averaging %d samples -> 250 Hz\n", fs, g_decim);
    clCError e; memset(&e, 0, sizeof e);
    clCDevice_Start(dev, &e);
    g_started = 1; g_last_data = now_s();
    fprintf(stderr, "[bridge] streaming started\n");
}

static void on_mode(clCDevice dev, clCDevice_Mode m) noexcept {
    static const char *nm[] = {"resistance", "signal", "signal+resistance", "start MEMS", "stop MEMS", "start PPG", "stop PPG"};
    if (dev != g_device) return;
    fprintf(stderr, "[bridge] %s headphones mode: %s\n", clock_str(), (m >= 0 && m <= 6) ? nm[m] : "?");
}
static volatile int g_battery = -1;
static void on_battery(clCDevice dev, uint8_t b) noexcept {
    if (dev != g_device) return;
    if (g_battery < 0 || abs((int)b - g_battery) >= 5) fprintf(stderr, "[bridge] %s battery %d %%%s\n", clock_str(), b, b <= 15 ? "  - LOW, charge the headphones" : "");
    g_battery = b;
}
static volatile double g_beat = 0;            /* main loop heartbeat */
static void *supervisor(void *) {             /* if the Neiry library hangs, quit: run_headset.sh starts the driver again */
    double since = now_s(); long last = -1;
    while (!g_stop) {
        sleep(1);
        double t = now_s();
        if (g_beat > 0 && t - g_beat > 20) {
            fprintf(stderr, "[bridge] %s the driver is stuck (no progress for 20 s) - quitting so it can be started again\n", clock_str());
            _exit(3);
        }
        if (g_sent != last) { last = g_sent; since = t; }
        if (g_ever_sent && t - since > 45) {
            fprintf(stderr, "[bridge] %s no EEG for 45 s even after reconnecting - quitting so it can be started again\n", clock_str());
            _exit(4);
        }
    }
    return NULL;
}

static void on_err(clCDevice dev, const char *msg) noexcept { (void)dev; fprintf(stderr, "[bridge] device error: %s\n", msg ? msg : "?"); }

static void on_list(clCDeviceLocator loc, clCDeviceInfoList list, clCDeviceLocator_FailReason why) noexcept {
    (void)loc;
    if (why == clCDeviceLocator_FailReason_BluetoothDisabled) {
        fprintf(stderr, "[bridge] Bluetooth adapter not found or switched off (bluetoothctl power on)\n");
        g_list_done = 1; return;
    }
    int n = clCDeviceInfoList_GetCount(list, NULL);
    fprintf(stderr, "[bridge] search finished: %d device(s)\n", n);
    for (int i = 0; i < n; i++) {
        clCDeviceInfo d = clCDeviceInfoList_GetDeviceInfo(list, i, NULL);
        const char *ser = clCDeviceInfo_GetSerial(d), *nm = clCDeviceInfo_GetName(d);
        fprintf(stderr, "    %s  serial %s  type %d\n", nm ? nm : "?", ser ? ser : "?", (int)clCDeviceInfo_GetType(d));
        if (!g_found && ser && (!g_want_serial[0] || strcmp(ser, g_want_serial) == 0)) {
            snprintf(g_serial, sizeof g_serial, "%s", ser); g_found = 1;
        }
    }
    g_list_done = 1;
}

int main(int argc, char **argv) {
    clCDeviceType type = clCDeviceType_Headphones;
    double test_drop = 0, test_restart = 0;
    int search = 15; double seconds = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--type") && i + 1 < argc) {
            const char *t = argv[++i];
            type = !strcmp(t, "sinwave") ? clCDeviceType_SinWave : !strcmp(t, "noise") ? clCDeviceType_Noise :
                   !strcmp(t, "any") ? clCDeviceType_Any : clCDeviceType_Headphones;
        } else if (!strcmp(argv[i], "--serial") && i + 1 < argc) snprintf(g_want_serial, sizeof g_want_serial, "%s", argv[++i]);
        else if (!strcmp(argv[i], "--host") && i + 1 < argc) g_host = argv[++i];
        else if (!strcmp(argv[i], "--port") && i + 1 < argc) g_port = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--search") && i + 1 < argc) search = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--seconds") && i + 1 < argc) seconds = atof(argv[++i]);
        else if (!strcmp(argv[i], "--test-drop") && i + 1 < argc) test_drop = atof(argv[++i]);   /* test: force a drop */
        else if (!strcmp(argv[i], "--test-restart") && i + 1 < argc) test_restart = atof(argv[++i]);
        else if (!strcmp(argv[i], "--test-freeze") && i + 1 < argc) g_test_freeze = atof(argv[++i]); /* test: stop data */
        else { fprintf(stderr, "usage: capsule_bridge [--type headphones|any|sinwave|noise] [--serial S] [--host H] [--port P] [--search S] [--seconds N]\n"); return 2; }
    }
    signal(SIGINT, on_sig); signal(SIGTERM, on_sig); signal(SIGPIPE, SIG_IGN);
    setvbuf(stderr, NULL, _IONBF, 0);
    fprintf(stderr, "[bridge] Capsule library %s; looking for device type %d for %d s ...\n",
            clCCapsule_GetVersionString(), (int)type, search);
    clCError e; memset(&e, 0, sizeof e);
    const char *logdir = getenv("CAPSULE_LOG_DIR");
    g_locator = logdir ? clCDeviceLocator_CreateWithLogDirectory(logdir, &e) : clCDeviceLocator_Create(&e);
    if (!g_locator) { fprintf(stderr, "[bridge] cannot start the Capsule library: %s\n", e.message); return 1; }
    clCDeviceLocator_SetOnDeviceListEvent(g_locator, on_list);
    g_t0 = now_s();
    double t0 = g_t0, last = t0, t_req = 0; long last_sent = 0; int tries = 0, warned = 0, soft = 0; double t_soft = 0;
    { pthread_t th; pthread_create(&th, NULL, supervisor, NULL); pthread_detach(th); }
    while (!g_stop) {
        g_beat = now_s();
        if (g_lost && g_device) {                               /* headphones dropped */
            g_lost = 0; g_reconnects++;
            pthread_mutex_lock(&g_lock); g_acc_n = 0; for (int j = 0; j < 4; j++) g_acc[j] = 0; pthread_mutex_unlock(&g_lock);
            if (0) {                                            /* (quick reconnect of the same object gave no data in tests) */
                soft++;
                fprintf(stderr, "[bridge] %s reconnecting to %s (attempt %d, quick) ...\n", clock_str(), g_serial, g_reconnects);
                sleep(2);
                memset(&e, 0, sizeof e);
                clCDevice_Connect(g_device, false, &e);
                if (e.code != clCError_OK) fprintf(stderr, "[bridge] connect: %s\n", e.message);
                t_soft = now_s();
                continue;
            }
            soft = 0;                                           /* then: forget the device, search and connect fresh */
            fprintf(stderr, "[bridge] %s reconnecting to %s (attempt %d) ...\n", clock_str(), g_serial, g_reconnects);
            { clCDevice d = g_device; g_device = NULL; clCDevice_Release(d); }
            g_lost = 0;
            snprintf(g_want_serial, sizeof g_want_serial, "%s", g_serial);
            g_found = 0; g_list_done = 0; tries = 0;
            sleep(2);
            continue;
        }
        if (t_soft > 0 && g_device && !g_connected && now_s() - t_soft > 15) {   /* quick reconnect did not work */
            fprintf(stderr, "[bridge] %s quick reconnect did not work in 15 s\n", clock_str());
            t_soft = 0; g_lost = 1; continue;
        }
        if (g_connected) { if (t_soft > 0 && now_s() - t_soft > 60) soft = 0; t_soft = 0; }
        if (!g_found && !g_list_done && tries == 0) {
            clCDeviceLocator_RequestDevices(g_locator, type, search, &e); tries = 1; t_req = now_s(); warned = 0;
            fprintf(stderr, "[bridge] searching (Bluetooth) ...\n");
        }
        if (!g_found && !g_list_done && tries && !warned && now_s() - t_req > search + 15) {
            fprintf(stderr, "[bridge] PROBLEM: the Bluetooth search did not finish after %d s. The Neiry library could not "
                            "talk to Linux Bluetooth (BlueZ / D-Bus). Send this log to Claude.\n", search + 15);
            warned = 1;
        }
        if (!g_found && g_list_done) {
            fprintf(stderr, "[bridge] headphones not found - switch them on, keep them close, close other programs using them; searching again\n");
            g_list_done = 0; tries = 0; sleep(2);
        }
        if (g_found && !g_device) {
            fprintf(stderr, "[bridge] connecting to %s ...\n", g_serial);
            memset(&e, 0, sizeof e);
            g_device = clCDeviceLocator_CreateDevice(g_locator, g_serial, &e);
            if (!g_device) { fprintf(stderr, "[bridge] cannot create device: %s\n", e.message); return 1; }
            clCDevice_SetOnConnectionStatusChangedEvent(g_device, on_conn);
            clCDevice_SetOnEEGDataEvent(g_device, on_eeg);
            clCDevice_SetOnErrorEvent(g_device, on_err);
            clCDevice_SetOnModeSwitchedEvent(g_device, on_mode);
            clCDevice_SetOnBatteryChargeUpdateEvent(g_device, on_battery);
            memset(&e, 0, sizeof e);
            clCDevice_Connect(g_device, false, &e);            /* false = monopolar: A1, C3, C4, A2 separately */
            if (e.code != clCError_OK) fprintf(stderr, "[bridge] connect: %s\n", e.message);
        }
        clCDeviceLocator_Update(g_locator);
        double t = now_s();
        if (g_started && g_connected && g_device && g_last_data > 0 && t - g_last_data > 5.0) {
            {
                fprintf(stderr, "[bridge] %s no EEG from the headphones for 5 s - reconnecting\n", clock_str());
                g_last_data = 0; g_connected = 0; g_started = 0; 
                clCDevice_Disconnect(g_device, NULL);
                g_lost = 1;
            }
        }
        if (test_restart > 0 && t - t0 > test_restart && g_started && g_device) {
            fprintf(stderr, "[bridge] TEST: Stop + Start\n"); test_restart = 0;
            clCDevice_Stop(g_device, NULL); usleep(300000); clCDevice_Start(g_device, NULL);
        }
        if (test_drop > 0 && t - t0 > test_drop && g_connected && g_device) {
            fprintf(stderr, "[bridge] TEST: forcing a disconnect\n"); test_drop = 0;
            clCDevice_Disconnect(g_device, NULL);
        }
        if (t - last >= 5.0) {
            char amp[96] = "";
            pthread_mutex_lock(&g_lock);
            if (g_amp_n > 10) snprintf(amp, sizeof amp, ", signal A1 %.1f C3 %.1f C4 %.1f A2 %.1f uV", sqrt(g_amp_ss[0] / g_amp_n),
                                       sqrt(g_amp_ss[1] / g_amp_n), sqrt(g_amp_ss[2] / g_amp_n), sqrt(g_amp_ss[3] / g_amp_n));
            for (int j = 0; j < 4; j++) g_amp_ss[j] = 0;
            g_amp_n = 0;
            pthread_mutex_unlock(&g_lock);
            fprintf(stderr, "[bridge] %s %s, %s, %.0f samples/s to MI Live%s\n", clock_str(), g_connected ? "headphones connected" : "headphones NOT connected",
                    g_sock >= 0 ? "MI Live connected" : "waiting for MI Live", (g_sent - last_sent) / (t - last), amp);
            last_sent = g_sent; last = t;
        }
        if (seconds > 0 && t - t0 > seconds) break;
        usleep(20000);
    }
    if (g_device) { clCDevice_Stop(g_device, NULL); clCDevice_Disconnect(g_device, NULL); clCDevice_Release(g_device); }
    clCDeviceLocator_Destroy(g_locator);
    if (g_sock >= 0) close(g_sock);
    fprintf(stderr, "[bridge] stopped (%ld samples sent)\n", g_sent);
    return 0;
}
