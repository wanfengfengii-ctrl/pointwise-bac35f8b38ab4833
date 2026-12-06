def render_caption(speaker, phase, remaining):
    if phase == 'not_started':
        return f'{speaker} · 待开 · {remaining} 秒'
    if phase == 'speaking':
        return f'{speaker} · 发言中 · 剩余 {remaining} 秒'
    if phase == 'paused':
        return f'{speaker} · 暂停待裁决'
    if phase == 'finished':
        return f'{speaker} · 正式结束'
    raise ValueError(f'Unknown speaking phase: {phase}')
