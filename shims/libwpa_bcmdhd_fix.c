#include <stddef.h>
#include <stdint.h>

/* On 32-bit Android Bionic, RTLD_DEFAULT is -1 and RTLD_NEXT is -2 */
#define RTLD_NEXT ((void *)-2)
#define AF_PACKET 17
#define AF_NETLINK 16
#define NLMSG_ERROR 2

struct sockaddr_ll {
    uint16_t sll_family;
    uint16_t sll_protocol;
    int32_t  sll_ifindex;
    uint16_t sll_hatype;
    uint8_t  sll_pkttype;
    uint8_t  sll_halen;
    uint8_t  sll_addr[8];
};

struct sockaddr_nl {
    uint16_t nl_family;
    uint16_t nl_pad;
    uint32_t nl_pid;
    uint32_t nl_groups;
};

struct iovec {
    void *iov_base;
    size_t iov_len;
};

struct msghdr {
    void *msg_name;
    uint32_t msg_namelen;
    struct iovec *msg_iov;
    size_t msg_iovlen;
    void *msg_control;
    size_t msg_controllen;
    int msg_flags;
};

extern void *dlsym(void *handle, const char *symbol);
extern int usleep(uint32_t usec);

typedef long (*sendto_fn)(int, const void *, size_t, int, const void *, uint32_t);
typedef long (*send_chk_fn)(int, const void *, size_t, size_t, int, const void *, uint32_t);
typedef long (*sendmsg_fn)(int, const struct msghdr *, int);
typedef long (*recvmsg_fn)(int, struct msghdr *, int);

static void copy_bytes(void *dst, const void *src, size_t n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (size_t i = 0; i < n; i++) d[i] = s[i];
}

static void zero_bytes(void *dst, size_t n) {
    uint8_t *d = (uint8_t *)dst;
    for (size_t i = 0; i < n; i++) d[i] = 0;
}

#define MAX_DEFERRED 4
#define MAX_MSG_BYTES 512

struct deferred_nl {
    int fd;
    int flags;
    size_t len;
    uint8_t data[MAX_MSG_BYTES];
    uint8_t addr[16];
    uint32_t addrlen;
};

static int waiting_for_4_of_4 = 0;
static int deferred_fd = -1;
static int deferred_count = 0;
static int pending_ack_idx = 0;
static struct deferred_nl deferred[MAX_DEFERRED];

static sendmsg_fn get_real_sendmsg(void) {
    static sendmsg_fn fn = 0;
    if (!fn) fn = (sendmsg_fn)dlsym(RTLD_NEXT, "sendmsg");
    return fn;
}

static recvmsg_fn get_real_recvmsg(void) {
    static recvmsg_fn fn = 0;
    if (!fn) fn = (recvmsg_fn)dlsym(RTLD_NEXT, "recvmsg");
    return fn;
}

static void flush_deferred_keys(void) {
    if (deferred_count == 0) return;
    /* Let bcmdhd transmit unencrypted EAPOL 4/4 over SDIO+air before installing PTK */
    usleep(25000);
    sendmsg_fn real_sendmsg = get_real_sendmsg();
    recvmsg_fn real_recvmsg = get_real_recvmsg();

    for (int i = 0; i < deferred_count; i++) {
        struct iovec iov;
        iov.iov_base = deferred[i].data;
        iov.iov_len = deferred[i].len;
        struct msghdr mh;
        zero_bytes(&mh, sizeof(mh));
        if (deferred[i].addrlen > 0) {
            mh.msg_name = deferred[i].addr;
            mh.msg_namelen = deferred[i].addrlen;
        }
        mh.msg_iov = &iov;
        mh.msg_iovlen = 1;
        real_sendmsg(deferred[i].fd, &mh, deferred[i].flags);

        /* Drain the real kernel NLMSG_ERROR ACK so libnl stays in sync */
        uint8_t ackbuf[256];
        struct iovec riov;
        riov.iov_base = ackbuf;
        riov.iov_len = sizeof(ackbuf);
        struct msghdr rmh;
        zero_bytes(&rmh, sizeof(rmh));
        rmh.msg_iov = &riov;
        rmh.msg_iovlen = 1;
        real_recvmsg(deferred[i].fd, &rmh, 0);
    }
    deferred_count = 0;
    pending_ack_idx = 0;
    deferred_fd = -1;
}

static void handle_eapol_tx(long ret, const void *buf, size_t len,
                            const void *dest_addr, uint32_t addrlen) {
    if (ret <= 0 || !dest_addr || addrlen < sizeof(struct sockaddr_ll)) return;
    const struct sockaddr_ll *sll = (const struct sockaddr_ll *)dest_addr;
    if (sll->sll_family != AF_PACKET || sll->sll_protocol != 0x8e88) return;
    if (len < 7) return;
    const uint8_t *b = (const uint8_t *)buf;
    uint16_t keyinfo = ((uint16_t)b[5] << 8) | b[6];
    if (keyinfo == 0x010a) {
        /* EAPOL-Key 2/4 sent: defer any PTK NEW_KEY/SET_KEY until after 4/4 */
        waiting_for_4_of_4 = 1;
        deferred_count = 0;
        pending_ack_idx = 0;
        deferred_fd = -1;
    } else if (keyinfo == 0x030a && waiting_for_4_of_4) {
        /* EAPOL-Key 4/4 just sent unencrypted: now install deferred PTK */
        waiting_for_4_of_4 = 0;
        flush_deferred_keys();
    }
}

long sendto(int sockfd, const void *buf, size_t len, int flags,
            const void *dest_addr, uint32_t addrlen) {
    static sendto_fn real_sendto = 0;
    if (!real_sendto) real_sendto = (sendto_fn)dlsym(RTLD_NEXT, "sendto");
    long ret = real_sendto(sockfd, buf, len, flags, dest_addr, addrlen);
    handle_eapol_tx(ret, buf, len, dest_addr, addrlen);
    return ret;
}

long __sendto_chk(int sockfd, const void *buf, size_t len, size_t buflen,
                  int flags, const void *dest_addr, uint32_t addrlen) {
    static send_chk_fn real_chk = 0;
    if (!real_chk) real_chk = (send_chk_fn)dlsym(RTLD_NEXT, "__sendto_chk");
    long ret = real_chk(sockfd, buf, len, buflen, flags, dest_addr, addrlen);
    handle_eapol_tx(ret, buf, len, dest_addr, addrlen);
    return ret;
}

long sendmsg(int sockfd, const struct msghdr *msg, int flags) {
    sendmsg_fn real_sendmsg = get_real_sendmsg();
    if (waiting_for_4_of_4 && msg && msg->msg_iovlen == 1 &&
        msg->msg_iov[0].iov_len >= 20 && msg->msg_iov[0].iov_len <= MAX_MSG_BYTES &&
        deferred_count < MAX_DEFERRED) {
        const uint8_t *p = (const uint8_t *)msg->msg_iov[0].iov_base;
        uint16_t nltype = p[4] | ((uint16_t)p[5] << 8);
        uint8_t genl_cmd = p[16];
        /* Defer NL80211_CMD_NEW_KEY (11) and NL80211_CMD_SET_KEY (10) until after 4/4 */
        if (nltype >= 16 && (genl_cmd == 10 || genl_cmd == 11)) {
            struct deferred_nl *d = &deferred[deferred_count++];
            d->fd = sockfd;
            d->flags = flags;
            d->len = msg->msg_iov[0].iov_len;
            copy_bytes(d->data, p, d->len);
            d->addrlen = (msg->msg_name && msg->msg_namelen <= sizeof(d->addr)) ? msg->msg_namelen : 0;
            if (d->addrlen > 0) copy_bytes(d->addr, msg->msg_name, d->addrlen);
            deferred_fd = sockfd;
            return (long)d->len;
        }
        /* If DEL_KEY (12) or DISCONNECT/CONNECT arrives, abort deferral cleanly */
        if (nltype >= 16 && (genl_cmd == 12 || genl_cmd == 46 || genl_cmd == 48)) {
            waiting_for_4_of_4 = 0;
            deferred_count = 0;
            pending_ack_idx = 0;
            deferred_fd = -1;
        }
    }
    return real_sendmsg(sockfd, msg, flags);
}

long recvmsg(int sockfd, struct msghdr *msg, int flags) {
    if (sockfd == deferred_fd && pending_ack_idx < deferred_count &&
        msg && msg->msg_iovlen >= 1 && msg->msg_iov[0].iov_len >= 36) {
        struct deferred_nl *d = &deferred[pending_ack_idx++];
        uint8_t *out = (uint8_t *)msg->msg_iov[0].iov_base;
        zero_bytes(out, 36);
        /* nlmsghdr: len=36, type=NLMSG_ERROR(2), flags=0, seq=orig_seq, pid=orig_pid */
        out[0] = 36;
        out[4] = NLMSG_ERROR;
        copy_bytes(out + 8, d->data + 8, 8);
        /* int error = 0 (bytes 16..19 already zero) */
        /* original nlmsghdr (bytes 20..35) */
        copy_bytes(out + 20, d->data, 16);
        if (msg->msg_name && msg->msg_namelen >= sizeof(struct sockaddr_nl)) {
            struct sockaddr_nl *snl = (struct sockaddr_nl *)msg->msg_name;
            zero_bytes(snl, sizeof(struct sockaddr_nl));
            snl->nl_family = AF_NETLINK;
            msg->msg_namelen = sizeof(struct sockaddr_nl);
        }
        msg->msg_controllen = 0;
        msg->msg_flags = 0;
        return 36;
    }
    return get_real_recvmsg()(sockfd, msg, flags);
}
