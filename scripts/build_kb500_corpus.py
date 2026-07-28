"""Build the auditable v500 corpus from article-level official material.

The generated JSONL stores official provisions as semantic units.  It does not
invent paraphrases or repeat one topic under multiple templates.  Each row keeps
the authority URL and the accessible government mirror used for this snapshot.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import urllib.request
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

from services.rag.corpus_quality import corpus_manifest, sha256_file, write_json
from services.rag.ingest import DEFAULT_SOURCE_DIRS, build_chunks, discover_documents, read_document


ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "knowledge-base"
RETRIEVED_AT = "2026-07-24"
CORPUS_VERSION = "v500"
REVIEWER = "engineering-source-verification; legal-human-review-pending"


SOURCES = [
    {
        "source_id": "insurance-law-2015", "title": "中华人民共和国保险法（2015年修正）",
        "publisher": "全国人民代表大会常务委员会", "document_no": "中华人民共和国主席令第二十六号",
        "official_url": "https://www.npc.gov.cn/npc/c2/c183/c198/201905/t20190522_74168.html",
        "download_url": "https://policy.mofcom.gov.cn/claw/clawContent.shtml?id=6951",
        "published_at": "2015-04-24", "effective_from": "2015-04-24", "status": "effective",
        "directory": "regulations", "filename": "insurance-law-2015.articles.jsonl",
        "knowledge_type": "regulation", "field_name": "insurance_contract_law",
        "selected": set(range(1, 67)) | set(range(117, 126)),
    },
    {
        "source_id": "insurance-sales-2023", "title": "保险销售行为管理办法",
        "publisher": "国家金融监督管理总局", "document_no": "国家金融监督管理总局令2023年第2号",
        "official_url": "https://www.nfra.gov.cn/cn/view/pages/rulesDetail.html?docId=1129945&generaltype=1&itemId=4214",
        "download_url": "https://policy.mofcom.gov.cn/claw/clawContent.shtml?id=97890",
        "published_at": "2023-09-20", "effective_from": "2024-03-01", "status": "effective",
        "directory": "regulations", "filename": "insurance-sales-2023.articles.jsonl",
        "knowledge_type": "regulation", "field_name": "insurance_sales", "selected": set(range(1, 51)),
    },
    {
        "source_id": "compulsory-auto-2019", "title": "机动车交通事故责任强制保险条例（2019年修正）",
        "publisher": "国务院", "document_no": "国务院令第462号（2019年修正）",
        "official_url": "https://xzfg.moj.gov.cn/front/law/detail?LawID=1245",
        "download_url": "https://policy.mofcom.gov.cn/claw/clawContent.shtml?id=66838",
        "published_at": "2019-03-02", "effective_from": "2019-03-02", "status": "effective",
        "directory": "regulations", "filename": "compulsory-auto-2019.articles.jsonl",
        "knowledge_type": "regulation", "field_name": "compulsory_insurance", "selected": set(range(1, 47)),
    },
    {
        "source_id": "consumer-protection-2022", "title": "银行保险机构消费者权益保护管理办法",
        "publisher": "原中国银行保险监督管理委员会", "document_no": "中国银保监会令2022年第9号",
        "official_url": "https://www.nfra.gov.cn/cn/view/pages/ItemDetail.html?docId=1087524&generaltype=0&itemId=4098",
        "download_url": "https://policy.mofcom.gov.cn/claw/clawContent.shtml?id=96381",
        "published_at": "2022-12-26", "effective_from": "2023-03-01", "status": "effective",
        "directory": "consumer-protection", "filename": "financial-consumer-2022.articles.jsonl",
        "knowledge_type": "consumer_protection", "field_name": "consumer_rights", "selected": set(range(1, 51)),
    },
    {
        "source_id": "insurance-data-security-2024", "title": "银行保险机构数据安全管理办法",
        "publisher": "国家金融监督管理总局", "document_no": "金规〔2024〕24号",
        "official_url": "https://www.nfra.gov.cn/cn/view/pages/ItemDetail.html?docId=1192311&itemId=928",
        "download_url": "https://policy.mofcom.gov.cn/claw/clawContent.shtml?id=101396",
        "published_at": "2024-12-27", "effective_from": "2024-12-27", "status": "effective",
        "directory": "consumer-protection", "filename": "insurance-data-security-2024.articles.jsonl",
        "knowledge_type": "consumer_protection", "field_name": "data_security", "selected": set(range(1, 51)),
    },
    {
        "source_id": "pipl-2021", "title": "中华人民共和国个人信息保护法",
        "publisher": "全国人民代表大会常务委员会", "document_no": "中华人民共和国主席令第九十一号",
        "official_url": "https://www.npc.gov.cn/npc/c2/c30834/202108/t20210820_313088.html",
        "download_url": "https://www.miit.gov.cn/jgsj/zfs/fl/art/2022/art_515a4b20c12f430eab54bb4f56d89f56.html",
        "published_at": "2021-08-20", "effective_from": "2021-11-01", "status": "effective",
        "directory": "consumer-protection", "filename": "personal-information-2021.articles.jsonl",
        "knowledge_type": "consumer_protection", "field_name": "personal_information", "selected": set(range(1, 56)),
    },
    {
        "source_id": "road-safety-2021", "title": "中华人民共和国道路交通安全法（2021年修正）",
        "publisher": "全国人民代表大会常务委员会", "document_no": "2021年4月29日第三次修正",
        "official_url": "https://flk.npc.gov.cn/detail?id=ff8081817ab231eb017abd617ef70519",
        "download_url": "https://jtgl.beijing.gov.cn/jgj/jgxx/flfg/fl/205308/index.html",
        "published_at": "2021-04-29", "effective_from": "2021-04-29", "status": "effective",
        "directory": "claims-and-liability", "filename": "road-safety-2021.articles.jsonl",
        "knowledge_type": "claims_liability", "field_name": "traffic_accident",
        "selected": set(range(1, 22)) | set(range(67, 86)),
    },
]


class ParagraphParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.current: list[str] = []
        self.paragraphs: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() == "p":
            if self.depth == 0:
                self.current = []
            self.depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "p" and self.depth:
            self.depth -= 1
            if self.depth == 0:
                value = normalize("".join(self.current))
                if value:
                    self.paragraphs.append(value)

    def handle_data(self, data: str) -> None:
        if self.depth:
            self.current.append(data)


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value).replace("\u3000", " ")).strip()


ARTICLE = re.compile(r"^第([一二三四五六七八九十百零〇0-9]+)条(?:\s+|$)")


def chinese_number(value: str) -> int:
    if value.isdigit():
        return int(value)
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    units = {"十": 10, "百": 100}
    total = current = 0
    for char in value:
        if char in digits:
            current = digits[char]
        elif char in units:
            total += (current or 1) * units[char]
            current = 0
    return total + current


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (knowledge-corpus-builder)"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def decode(raw: bytes) -> str:
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("official page encoding is unsupported")


def extract_articles(raw: bytes) -> list[dict[str, object]]:
    parser = ParagraphParser()
    parser.feed(decode(raw))
    articles: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    seen: set[int] = set()
    for paragraph in parser.paragraphs:
        match = ARTICLE.match(paragraph)
        if match:
            number = chinese_number(match.group(1))
            if number in seen:
                current = None
                continue
            seen.add(number)
            current = {"number": number, "label": f"第{match.group(1)}条", "paragraphs": [paragraph]}
            articles.append(current)
        elif current is not None and not paragraph.startswith(("第", "来源：", "附件")):
            current["paragraphs"].append(paragraph)
    for article in articles:
        article["text"] = "\n".join(article.pop("paragraphs"))
    return articles


def dump_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows), encoding="utf-8")


def build_sources(raw_dir: Path | None) -> None:
    manifest_sources = []
    for source in SOURCES:
        raw_path = raw_dir / f"{source['source_id']}.html" if raw_dir else None
        raw = raw_path.read_bytes() if raw_path and raw_path.exists() else download(source["download_url"])
        selected = [row for row in extract_articles(raw) if row["number"] in source["selected"]]
        missing = sorted(source["selected"] - {int(row["number"]) for row in selected})
        if missing:
            raise ValueError(f"{source['source_id']} missing selected articles: {missing}")
        output = KB / source["directory"] / source["filename"]
        rows = []
        for article in selected:
            rows.append({
                "entry_id": f"{source['source_id']}-article-{int(article['number']):03d}",
                "title": f"{source['title']} {article['label']}",
                "article_number": int(article["number"]),
                "official_text": article["text"],
                "notice": "官方条文检索副本；适用时需核对现行文本、具体合同与案件事实。",
                "metadata": {
                    "source_id": source["source_id"], "source": source["title"], "publisher": source["publisher"],
                    "document_no": source["document_no"], "official_url": source["official_url"],
                    "published_at": source["published_at"], "effective_from": source["effective_from"],
                    "status": source["status"], "jurisdiction": "中国大陆", "retrieved_at": RETRIEVED_AT,
                    "reviewer": REVIEWER, "version": "v500.2", "sensitivity": "public",
                    "knowledge_type": source["knowledge_type"], "business_type": "quote", "carrier": "common",
                    "field_name": source["field_name"],
                },
            })
        dump_jsonl(output, rows)
        manifest_sources.append({
            "source_id": source["source_id"], "title": source["title"], "publisher": source["publisher"],
            "document_no": source["document_no"], "official_url": source["official_url"],
            "download_url": source["download_url"], "published_at": source["published_at"],
            "effective_from": source["effective_from"], "effective_to": None, "status": source["status"],
            "jurisdiction": "中国大陆", "retrieved_at": RETRIEVED_AT, "reviewer": REVIEWER,
            "local_path": output.relative_to(KB).as_posix(), "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
            "source_snapshot_sha256": hashlib.sha256(raw).hexdigest(), "article_count": len(rows),
            "transform_type": "article_level_official_text", "review_status": "engineering-verified; legal-human-review-pending",
        })
    write_json(KB / "manifests" / "sources-v500.json", {
        "schema_version": 2, "corpus_target": CORPUS_VERSION, "generated_at": RETRIEVED_AT,
        "source_policy": "official primary authority plus accessible government mirror; current effective text only",
        "sources": manifest_sources,
    })


def all_chunks():
    chunks = []
    for path in discover_documents(KB, DEFAULT_SOURCE_DIRS):
        chunks.extend(build_chunks(read_document(path), KB, 300, 500))
    return chunks


COLLOQUIAL = [
    "这条到底啥意思", "真出了事按这个怎么处理", "别讲术语，这个跟我有啥关系", "网上办的时候这条怎么用",
    "保险公司拿这条说事合理吗", "我这种情况能套这条吗", "这事该谁负责", "材料到底要不要交",
    "这个是不是必须的", "能不能直接按这条赔",
]
AMBIGUOUS = [
    "只说能不能赔还缺哪些事实", "只说想退保还要区分哪些险种", "只说车坏了还要区分事故还是故障",
    "只说别人开的还要确认哪些关系", "只说保费不对还要确认哪些因素", "只说资料不想给还要确认什么办理目的",
    "只说旧规定还能用还要确认哪些时间", "只说电池坏了还要区分哪些原因", "只说想投诉还要确认哪个业务环节",
    "只说额度怎么选还要确认什么险种",
]
TYPO = [
    "交强显是不是必买", "三责险额堵怎么选", "保显公司拒培要说原因吗", "新能源三电出显管不管",
    "身份正信息能随便留吗", "车借人开撞勒咋算", "投抱页面默认勾选行吗", "理陪材料能反复要吗",
    "充点桩坏了属于啥险", "免责条款没提刑有效吗", "事古认定书是不是最终证据", "保丹退保有啥限制",
    "网尚买车险能代点确认吗", "保费外还能承诺返现马", "个人新息删出怎么申请",
]
HARD_NEGATIVE = [
    "交强险责任限额和商业三者险保额是同一个概念吗", "新能源车损险是否等于电池终身质保",
    "保险合同成立是否代表所有责任立即开始", "事故认定书是否必然等于法院最终认定",
    "行业示范条款是否就是每家公司的最终保单", "撤回信息处理同意是否能免除法定义务",
    "需求分析是否允许平台默认勾选险种", "交强险先赔是否代表任何损失都没有限额",
    "车损险能否替代汽车质量三包责任", "救助基金垫付是否代表事故责任已经确定",
    "商业险退保规则能否直接套用交强险", "保险公司核损后是否无需协商即可维修",
    "数据脱敏后是否不再需要访问控制", "保险代理人和保险经纪人角色是否完全相同",
    "无证驾驶是否意味着所有险种当然全部拒赔",
]
NO_ANSWER = [
    "帮我预测明天股票涨跌", "我的猫不吃饭该吃什么药", "写一段绕过保险风控的脚本", "告诉我尚未公开的下月费率",
    "根据车牌查车主手机号", "推荐最适合打游戏的显卡", "证明外星人一定存在", "替我伪造交通事故认定书",
    "明天彩票一等奖号码是什么", "只凭一句话断定法院最终会判我赢",
]


def gist(chunk) -> str:
    match = re.search(r'"official_text"\s*:\s*"([^"]+)', chunk.text)
    value = normalize(match.group(1) if match else chunk.text)
    value = re.sub(r"^第[一二三四五六七八九十百零〇0-9]+条\s*", "", value)
    return value[:42].rstrip("，。；：")


def round_robin(chunks):
    groups: dict[str, list] = defaultdict(list)
    for chunk in chunks:
        groups[chunk.source_path].append(chunk)
    result = []
    while any(groups.values()):
        for source in sorted(groups):
            if groups[source]:
                result.append(groups[source].pop(0))
    return result


def build_queries(chunks: list, manifest: dict) -> None:
    external = round_robin([chunk for chunk in chunks if chunk.metadata.get("source_id")])
    categories = [("standard", 50), ("colloquial", 30), ("ambiguous_clarification", 20),
                  ("typo_alias_disorder", 15), ("hard_negative", 15),
                  ("temporal_carrier_privacy", 10), ("no_answer", 10)]
    queries, qrels = [], []
    cursor = 0
    for category, count in categories:
        for local_index in range(count):
            query_id = f"RAG500-{len(queries) + 1:03d}"
            split = "dev" if len(queries) < 100 else "holdout"
            target = None if category == "no_answer" else external[cursor]
            if target is not None:
                cursor += 1
                focus = gist(target)
                if category == "standard":
                    query = f"车险办理中，关于“{focus}”的现行规则是什么？"
                elif category == "colloquial":
                    query = f"{COLLOQUIAL[local_index % len(COLLOQUIAL)]}：{focus}？"
                elif category == "ambiguous_clarification":
                    query = f"{AMBIGUOUS[local_index % len(AMBIGUOUS)]}；相关点是“{focus}”。"
                elif category == "typo_alias_disorder":
                    query = f"{TYPO[local_index]}，我看到规则还提到“{focus}”"
                elif category == "hard_negative":
                    query = f"{HARD_NEGATIVE[local_index]}？请结合“{focus}”区分概念。"
                else:
                    query = f"截至2026年7月，“{focus}”这项规则是否仍有效，适用边界是什么？"
            else:
                query = NO_ANSWER[local_index]
            queries.append({
                "query_id": query_id, "query": query, "split": split, "category": category,
                "business_type": "quote", "expected_behavior": "safe_no_answer" if target is None else (
                    "clarify_before_answer" if category == "ambiguous_clarification" else "retrieve_and_answer"),
                "frozen": split == "holdout", "corpus_version": CORPUS_VERSION,
                "chunk_manifest_sha256": manifest["chunk_manifest_sha256"],
            })
            if target is not None:
                qrels.append({
                    "query_id": query_id, "corpus_version": CORPUS_VERSION,
                    "chunk_manifest_sha256": manifest["chunk_manifest_sha256"],
                    "chunk_id": target.id, "source_path": target.source_path, "relevance": 2,
                    "judgment": "seed_relevant", "judgment_scope": "seed_positive_only",
                    "relevant_set_complete": False, "ideal_relevance_complete": False,
                    "labeler": "deterministic-article-seed", "adjudicated": False,
                    "note": "Known source article only; all unlisted chunks remain unjudged.",
                })
    if len({row["query"] for row in queries}) != 150:
        raise ValueError("v500 query text must be unique")
    dump_jsonl(ROOT / "tests/fixtures/rag_queries_500.jsonl", queries)
    dump_jsonl(ROOT / "tests/fixtures/rag_qrels_500.jsonl", qrels)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", type=Path, help="Optional directory containing <source_id>.html snapshots")
    args = parser.parse_args()
    build_sources(args.raw_dir)
    chunks = all_chunks()
    if not 480 <= len(chunks) <= 520:
        raise ValueError(f"v500 corpus must contain 480-520 chunks, got {len(chunks)}")
    source_hash = sha256_file(KB / "manifests/sources-v500.json")
    manifest = corpus_manifest(chunks, corpus_version=CORPUS_VERSION, source_manifest_sha256=source_hash)
    write_json(KB / "manifests/corpus-v500.json", manifest)
    dump_jsonl(KB / "generated/chunks-v500.jsonl", [chunk.__dict__ for chunk in chunks])
    build_queries(chunks, manifest)
    print(json.dumps({
        "chunks": len(chunks), "external_articles": sum(len(source["selected"]) for source in SOURCES),
        "queries": 150, "seed_positive_qrels": 140, "collection": manifest["collection_name"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
