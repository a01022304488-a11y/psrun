import React from 'react'
import { Table, Typography, Alert, Space, Tag } from 'antd'

const { Text, Paragraph } = Typography

/** 图位识别规则（与 suite.py 的 scan()/pair_*() 一一对应，改代码时同步这里） */
const ROWS = [
  ['主图1–5', '① 文件名以 主图1…主图5 结尾 ② 含「已选」→ 主图1 ③ 按颜色各取一张轮流填',
    '填不满报「主图N 起缺料」'],
  ['白底', '名字含 白底 / white → 含「透明」→ 角落实测纯白', '没有则跳过'],
  ['800透明', '透明图素材/ → 主图素材里含「透明」→ 真透明 PNG（alpha 透明≥25%）', '没有就现抠'],
  ['主图1-小图', '主图1-小图 (1).jpg、(2)…（模板有几个槽位放几张）', '槽位留空'],
  ['SKU', '文件名 ↔ 飞书颜色（归一化后匹配：去序号、去尾部「色」）', '报「文件名需含「黑色」」'],
  ['视频图2 / 3', '文件名以 视频图2 / 视频图3 结尾', '缺料'],
  ['视频图2-小图', '视频图2-小图1.jpg', '槽位留空'],
  ['视频图4 / 5', '视频图4<颜色名>.jpg，按色逐格取；该色没放就回退 SKU 那张', '少一格'],
  ['视频图4 背面', '视频图4<颜色>_背面.jpg，没有用 视频图4背面.jpg', '该格空'],
  ['详情页', '子目录名含 详情 / 790 / 750，取图片最多的，整目录搬到输出 790/', '不搬'],
  ['吊牌', '模板生成，不需要素材', '—'],
]

export default function MaterialRules({ compact }: { compact?: boolean }) {
  return (
    <div>
      <Paragraph style={{ marginBottom: 8, fontSize: 13 }}>
        <b>两种组织方式，自动判断：</b>
      </Paragraph>
      <ul style={{ margin: '0 0 12px 18px', padding: 0, fontSize: 13, lineHeight: 1.9 }}>
        <li><b>分子夹</b>（子夹里有图时）：<Text code>主图素材/</Text>（也认 <Text code>SKU素材</Text>、
          <Text code>SKU图素材</Text>）、<Text code>视频图素材/</Text>、可选 <Text code>透明图素材/</Text>。
          <Text type="danger">根目录下散落的图不读</Text>。</li>
        <li><b>平铺</b>（没有子夹，或子夹都是空的）：按文件名归类 —— 含「视频」→视频图；含「主图/白底/正面」→主图；其余→SKU。</li>
      </ul>

      <Table size="small" rowKey={r => r[0]} pagination={false} dataSource={ROWS}
        columns={[
          { title: '图位', width: 120, render: (r: string[]) => <Text strong>{r[0]}</Text> },
          { title: '怎么认（按优先级）', render: (r: string[]) => <span style={{ fontSize: 12 }}>{r[1]}</span> },
          { title: '认不到时', width: 150, render: (r: string[]) =>
            <Text type="secondary" style={{ fontSize: 12 }}>{r[2]}</Text> },
        ]} />

      <Paragraph style={{ margin: '12px 0 4px', fontSize: 13 }}>
        <b>推荐命名</b>（不强制，但想精确控制某一张就得靠名字）
      </Paragraph>
      <pre style={{
        background: '#fafafa', border: '1px solid #f0f0f0', borderRadius: 4, padding: 10,
        fontSize: 12, lineHeight: 1.7, margin: 0, whiteSpace: 'pre-wrap',
      }}>{`<款号>/
  主图素材/     主图1.jpg 主图2.jpg … 主图5.jpg ｜ 主图1-小图 (1).jpg ｜ 白底.jpg 透明.png
  视频图素材/   视频图2.jpg 视频图3.jpg ｜ 视频图2-小图1.jpg
                视频图4黑色.jpg 视频图4灰色.jpg ｜ 视频图4黑色_背面.jpg ｜ 视频图51.jpg…
  SKU素材/      黑色.jpg 灰色.jpg 咖啡色.jpg   ← 名字 = 飞书颜色名
  790images/    详情页（目录名含 790 / 详情 都行）`}</pre>

      <Space direction="vertical" style={{ marginTop: 10, width: '100%' }} size={6}>
        <Alert type="warning" showIcon style={{ padding: '6px 10px' }}
          message={<span style={{ fontSize: 12 }}>
            坑① 建了 <Text code>主图素材/</Text> 却把图丢在根目录 → 走子夹分支，根目录的图读不到（要么全平铺，要么全放子夹）。
          </span>} />
        <Alert type="warning" showIcon style={{ padding: '6px 10px' }}
          message={<span style={{ fontSize: 12 }}>
            坑② 视频图4 必须带颜色名；<Text code>视频图4 (1).jpg</Text> 归一后是「视频图41」，尾部是数字 → 不算色名，会回退用 SKU 图。
          </span>} />
        {!compact && (
          <Alert type="info" showIcon style={{ padding: '6px 10px' }}
            message={<span style={{ fontSize: 12 }}>
              名字归一规则：去扩展名、空格、下划线、<Text code>-</Text>、<Text code>（）()</Text>、<Text code>[]</Text>；
              颜色再剥掉尾部数字和「色」。所以 <Text code>复古灰 (8).jpg</Text>、<Text code>复古灰色.jpg</Text> 算同一色。
              支持 jpg / jpeg / png / webp / tif / tiff。
            </span>} />
        )}
      </Space>
    </div>
  )
}

/** 文案规则（主图文案 / 副文案=卖点 / 视频图2文案）—— 与 suite.py 的 assign_titles / default_sell_for 对应 */
export function CopyRules() {
  return (
    <div>
      <Paragraph style={{ marginBottom: 8, fontSize: 13 }}>
        <b>三个文案框分别喂给母版的哪一层：</b>
      </Paragraph>
      <Table size="small" rowKey="k" pagination={false}
        dataSource={[
          { k: '主图文案', v: '标题。整串按母版标题层的字数拆成 2 行（如「弯刀垂顺」→ 弯刀 / 垂顺）' },
          { k: '副文案', v: '卖点文案（不是副标题）。填「卖点文案 / 标签 / 英文小字」那些层' },
          { k: '视频图2文案', v: '视频图2 那个母版的标题；留空就用主图文案拆行' },
        ]}
        columns={[
          { title: '输入框', width: 110, render: (r: any) => <Text strong>{r.k}</Text> },
          { title: '实际作用', render: (r: any) => <span style={{ fontSize: 12 }}>{r.v}</span> },
        ]} />

      <Paragraph style={{ margin: '12px 0 4px', fontSize: 13 }}>
        <b>副文案（卖点）留空时怎么生成</b> —— 纯规则，没有大模型参与
      </Paragraph>
      <ol style={{ margin: '0 0 10px 18px', fontSize: 13, lineHeight: 1.9 }}>
        <li>加绒款：固定 <Text code>加绒加厚&amp;保暖亲肤</Text>（加绒是登记事实）。</li>
        <li>常规款：读面料成分，占比 &lt;10% 的成分跳过；聚酯纤维 / 涤纶 / 聚酯进黑名单，不写进卖点。</li>
        <li>成分占比合计明显不合理（&gt;105% 或 &lt;50%，多半是拼接脏值）→ 整串不用，只给风格词。</li>
        <li>棉：100% 写 <Text code>纯棉面料</Text>，混纺写 <Text code>含棉面料</Text>；其它成分取前 4 字。</li>
        <li>风格词按品名取词库（牛仔裤 / 休闲裤 / 针织裤），并跳过与面料冲突的词（棉多不写「垂顺」）。</li>
        <li>拼成 <Text code>材质&amp;风格</Text>；没有可用材质就 <Text code>风格&amp;不挑身材</Text> —— 绝不编造材质。</li>
      </ol>

      <Space direction="vertical" size={6} style={{ width: '100%' }}>
        <Alert type="warning" showIcon style={{ padding: '6px 10px' }}
          message={<span style={{ fontSize: 12 }}>
            字数要和母版对得上：母版卖点层是 4 字就填 4 字，否则会换词池、丢面料事实或压字号。
          </span>} />
        <Alert type="info" showIcon style={{ padding: '6px 10px' }}
          message={<span style={{ fontSize: 12 }}>
            「副标题」是另一回事：写成 <Text code>主标题：X / 副标题：Y</Text> 才会解析；不这么写就按拆行处理。
          </span>} />
      </Space>
    </div>
  )
}
