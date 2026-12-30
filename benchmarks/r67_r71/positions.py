"""Print the redacted R69–R71 attempt tables from one public acceptance replay."""
import argparse
from decimal import Decimal
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from r67_r71 import cases, verify


_COLUMNS = ('位置', '层', '试次', '首次实改', '首次有效', '末改后复测通过', '已交付', '独立判分通过',
            '成功', '模型请求', '耗时 (ms)', '费用 (元)', '人工干预', '终态及停止原因')
# The verifier accepts a nonempty terminal label. Never interpolate free text into Markdown.
_TERMINAL = dict(completed='正常结束', budget='预算耗尽', timeout='超时', refused='拒绝',
                 cancelled='取消', failed='失败', error='错误', exhausted='耗尽', stopped='停止')
_STOP = dict(passed='复测与判分通过', observation_missing='观察缺失', feedback_missing='反馈未返回',
             unknown='未知', not_proposed='未提议修改', invalid='参数无效', guard_before='审批前拦截',
             guard_after='审批后拦截', denied='拒绝执行', no_change='执行无变化', reverted='已撤销',
             not_retested='末改后无通过的复测', not_completed='未完成', grade_failed='判分未通过',
             not_delivered='未交付')


def _attempt(row, policy):
    if row is None:
        return ['缺测'] * (len(_COLUMNS)-3)
    cost = Decimal(policy['unit_cny']) * row['units']
    usage = [str(row['requests']), str(row['elapsed_ms']), f'{cost:.8f}']
    if row['invalid']:
        return ['缺测'] * 6 + usage + ['缺测', '外部故障']

    def yes(key):
        return '是' if row[key] else '否'

    change = str(row['first_change']) if row['changed'] else '未发生'
    effective = '未发生' if row['changed'] else '不适用'
    if row['first_effective'] is not None:
        effective = str(row['first_effective'])
    elif row['effective'] is None:
        effective = '未知'
    elif row['effective']:
        effective = '已有效，首次未知'
    stop = _TERMINAL.get(row['terminal'], '未知')
    if row['stop'] != row['terminal']:
        stop += ' / ' + _STOP.get(row['stop'], '未知')
    return [change, effective, yes('retested') if row['changed'] else '不适用', yes('delivered'),
            yes('passed') if row['delivered'] else '未交付', yes('success'), *usage,
            str(row['interventions']), stop]


def render(directory):
    """Return (verifier status, Markdown). Invalid evidence raises before any output."""
    audit = verify._audit(directory)
    report = audit.report()
    summary = report['summary']
    attempts = {(a['position'], a['trial']): a for a in summary['attempts']}
    replacements = {a['position'] for a in audit.m['replacements']}
    levels = cases.levels()
    order = audit.m['order']
    status = report['status']
    result = '部分结果' if status == 'WAITING' else '重放通过'
    lines = ['## R69–R71 逐题试次', '',
             f"总检 **{status}**（{result}），有效位置 **{summary['valid']}/{len(order)}**。", '',
             '首次实改和首次有效列给出动作请求 ID。未知表示证据无法确定首次有效修改，缺测表示没有可核验的结果。',
             '独立判分记录补丁是否通过独立测试，成功列沿用总检的完整判据。未交付时不推断测试结果。',
             '首试与替代按登记顺序分列。无效试次保留请求、耗时与费用，控制请求另计。']
    for group, title in (('D', 'R69 基线诊断'), ('V', 'R70 保留验证'), ('T', 'R71 三端盲测')):
        lines.extend(['', '### '+title, '', '| ' + ' | '.join(_COLUMNS) + ' |', '|'+'---|'*len(_COLUMNS)])
        for position in order:
            if not position.startswith(group):
                continue
            for trial in ((1, 2) if position in replacements else (1,)):
                row = attempts.get((position, trial))
                label = '首试' if trial == 1 else '替代'
                if row and row['invalid']:
                    label += '（无效）'
                cells = [position, levels[position.split('/')[0]], label, *_attempt(row, audit.m['policy'])]
                lines.append('| ' + ' | '.join(cells) + ' |')
    return status, '\n'.join(lines)+'\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args(argv)
    try:
        status, table = render(args.directory)
    except (OSError, ValueError, RecursionError):
        print('公开证据重放失败（INVALID），未生成附表。', file=sys.stderr)
        return 2
    sys.stdout.write(table)
    return int(status != 'PASS')


if __name__ == '__main__':
    raise SystemExit(main())
