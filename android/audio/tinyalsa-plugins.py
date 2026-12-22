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
