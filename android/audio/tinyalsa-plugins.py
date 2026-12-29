import sys
p=sys.argv[1]; s=open(p).read()
old='''    /* Default to hw_ops, attemp plugin open only if hw (/dev/snd/pcm*) open fails */
    pcm->ops = &hw_ops;
    pcm->fd = pcm->ops->open(card, device, flags, &pcm->data, NULL);
'''
new='''    /* MacBook build: a card definition (libsndcardparser.so) may claim one direction of a
     * device that also exists as hardware; that plugin then comes first. A plugin opens the
     * real device under it with PCM_FORCE_HW. Otherwise: hw first, plugin as fallback. */
    int force_hw = (flags & PCM_FORCE_HW) != 0;
    flags &= ~PCM_FORCE_HW;
    pcm->fd = -1;
#ifdef TINYALSA_USES_PLUGINS
    if (!force_hw) {
        struct snd_node *node = snd_utils_open_pcm(card, device);
        int claimed = 0;
        if (node && snd_utils_get_node_type(node) == SND_NODE_TYPE_PLUGIN &&
            snd_utils_get_int(node, (flags & PCM_IN) ? "capture" : "playback", &claimed) == 0 &&
            claimed) {
            pcm->snd_node = node;
            pcm->ops = &plug_ops;
            pcm->fd = pcm->ops->open(card, device, flags, &pcm->data, pcm->snd_node);
        } else if (node) {
            snd_utils_close_dev_node(node);
        }
    }
#endif
    if (!pcm->snd_node) {
    pcm->ops = &hw_ops;
    pcm->fd = pcm->ops->open(card, device, flags, &pcm->data, NULL);
    }
'''
assert s.count(old)==1
s=s.replace(old,new)
old2='''    if (pcm->fd < 0) {
        int pcm_type;
        pcm->snd_node'''
new2='''    if (pcm->fd < 0 && !pcm->snd_node && !force_hw) {
        int pcm_type;
        pcm->snd_node'''
assert s.count(old2)==1
s=s.replace(old2,new2)
open(p,'w').write(s)
h=sys.argv[2]; t=open(h).read()
if 'PCM_FORCE_HW' not in t:
    t=t.replace('#define PCM_NONBLOCK 0x00000010','#define PCM_NONBLOCK 0x00000010\n\n/** MacBook build: open the hardware device even if a plugin claims it (for plugins). */\n#define PCM_FORCE_HW 0x00100000',1)
    open(h,'w').write(t)
print('ok')

# 2. Capture plugins start on the first read, as the kernel does for a prepared capture
#    stream (the audio HAL never calls pcm_start for capture).
pp=p.replace('pcm.c','pcm_plugin.c'); s=open(pp).read()
old='''    if (plugin->state != PCM_PLUG_STATE_RUNNING)
        return -EBADFD;

    return plug_data->ops->readi_frames(plugin, x);'''
new='''    if (plugin->state == PCM_PLUG_STATE_PREPARED) {
        /* MacBook build: auto-start, as the kernel does for a prepared capture stream */
        int ret = plug_data->ops->start(plugin);
        if (ret)
            return ret;
        plugin->state = PCM_PLUG_STATE_RUNNING;
    }
    if (plugin->state != PCM_PLUG_STATE_RUNNING)
        return -EBADFD;

    return plug_data->ops->readi_frames(plugin, x);'''
if new not in s:
    assert s.count(old)==1; open(pp,'w').write(s.replace(old,new)); print('ok2')

# 3. MAC_CARD (mac_card.h, mac_card.c): opening the hardware looks up the real card by name.
s=open(p).read()
if 'mac_card_real' not in s:
    a='    pcm->fd = pcm->ops->open(card, device, flags, &pcm->data, NULL);\n    }\n'
    assert s.count(a)==1; s=s.replace(a,a.replace('open(card,','open(mac_card_real(card),'))
    a='    fd = ops->open(card, device, flags, &data, snd_node);\n\n#ifdef TINYALSA_USES_PLUGINS\n'
    assert s.count(a)==1; s=s.replace(a,a.replace('open(card,','open(mac_card_real(card),'))
    a='#include <tinyalsa/pcm.h>\n'; assert s.count(a)==1; s=s.replace(a,a+'#include <tinyalsa/mac_card.h>\n'); open(p,'w').write(s)
mp=p.replace('pcm.c','mixer.c'); s=open(mp).read()
if 'mac_card_real' not in s:
    a='h_status = mixer_grp_open(mixer, card, true);'; assert s.count(a)==1; s=s.replace(a,'h_status = mixer_grp_open(mixer, mac_card_real(card), true);')
    a='#include <tinyalsa/mixer.h>\n'; assert s.count(a)==1; s=s.replace(a,a+'#include <tinyalsa/mac_card.h>\n'); open(mp,'w').write(s)
print('ok3')

# 4. A card that takes no 16-bit samples (a screen's sound on newer Macs: 32-bit containers only) gets the same
#    samples in the container it takes, as alsa-lib's plug layer does.
s=open(p).read()
if 'pcm->widen' not in s:
    def r(a,b):
        global s
        assert s.count(a)==1,a; s=s.replace(a,b)
    r('''    struct snd_node *snd_node;
};

static int oops(''','''    struct snd_node *snd_node;
    /** MacBook build: how far 16-bit samples are shifted up into the card's 32-bit containers, or 0 */
    unsigned int widen;
};

static int oops(''')
    r('''    if (pcm->ops->ioctl(pcm->data, SNDRV_PCM_IOCTL_HW_PARAMS, &params)) {
        int errno_copy = errno;
        oops(pcm, errno, "cannot set hw params");
        return -errno_copy;
    }
''','''    const struct snd_pcm_hw_params wanted = params;
    int refused = pcm->ops->ioctl(pcm->data, SNDRV_PCM_IOCTL_HW_PARAMS, &params) ? errno : 0;
    pcm->widen = 0;
    if (refused == EINVAL && pcm->ops == &hw_ops && config->format == PCM_FORMAT_S16_LE &&
        !(pcm->flags & (PCM_IN | PCM_MMAP))) {
        static const struct { unsigned int format, shift; } wider[] = {
            { SNDRV_PCM_FORMAT_S24_LE, 8 }, { SNDRV_PCM_FORMAT_S32_LE, 16 } };
        for (unsigned int i = 0; i < ARRAY_SIZE(wider) && refused; i++) {
            params = wanted;
            param_set_mask(&params, SNDRV_PCM_HW_PARAM_FORMAT, wider[i].format);
            if (pcm->ops->ioctl(pcm->data, SNDRV_PCM_IOCTL_HW_PARAMS, &params) == 0) {
                pcm->widen = wider[i].shift;
                refused = 0;
            }
        }
    }
    if (refused) {
        /* say what the card does take */
        param_init(&params);
        if (pcm->ops->ioctl(pcm->data, SNDRV_PCM_IOCTL_HW_REFINE, &params))
            oops(pcm, refused, "cannot set hw params, the card takes none");
        else
            oops(pcm, refused, "cannot set hw params, the card takes formats %#x, %u-%u Hz, %u-%u channels",
                 param_to_mask(&params, SNDRV_PCM_HW_PARAM_FORMAT)->bits[0],
                 param_get_min(&params, SNDRV_PCM_HW_PARAM_RATE), param_get_max(&params, SNDRV_PCM_HW_PARAM_RATE),
                 param_get_min(&params, SNDRV_PCM_HW_PARAM_CHANNELS),
                 param_get_max(&params, SNDRV_PCM_HW_PARAM_CHANNELS));
        return -refused;
    }
''')
    r('''static int pcm_rw_transfer(struct pcm *pcm, void *data, unsigned int frames)
{
''','''/* MacBook build: writes 16-bit samples to a card that takes 32-bit containers. */
static int pcm_write_widened(struct pcm *pcm, const int16_t *data, unsigned int frames)
{
    int32_t wide[1024];
    const unsigned int channels = pcm->config.channels;
    unsigned int done = 0;

    while (done < frames) {
        unsigned int n = frames - done, most = ARRAY_SIZE(wide) / channels;
        struct snd_xferi transfer;

        if (n > most)
            n = most;
        for (unsigned int i = 0; i < n * channels; i++)
            wide[i] = (int32_t)data[done * channels + i] * (1 << pcm->widen);
        transfer.buf = wide;
        transfer.frames = n;
        transfer.result = 0;
        if (pcm->ops->ioctl(pcm->data, SNDRV_PCM_IOCTL_WRITEI_FRAMES, &transfer))
            return done ? (int)done : -1;
        done += transfer.result;
        if (transfer.result < (snd_pcm_sframes_t)n)
            break;
    }
    return done;
}

static int pcm_rw_transfer(struct pcm *pcm, void *data, unsigned int frames)
{
    if (pcm->widen)
        return pcm_write_widened(pcm, data, frames);

''')
    open(p,'w').write(s)
print('ok4')
