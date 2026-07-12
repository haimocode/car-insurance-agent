# Agent 闈㈣瘯璁捐璇勫璁板綍

鏈枃妗ｇ敤浜庤褰?`car-insurance-agent` 椤圭洰鐨勪笟鍔¤璁°€佹灦鏋勫喅绛栥€佹柟妗堣瘎瀹°€侀獙璇佺粨鏋滐紝浠ュ強闈㈣瘯瀹樺彲鑳借拷闂殑闂銆傛枃妗ｅ彧淇濈暀涓庨」鐩笟鍔¤兘鍔涖€丄gent 鏋舵瀯鍜屽伐绋嬪疄鐜扮洿鎺ョ浉鍏崇殑鍐呭銆?

## 浣跨敤瑙勫垯

姣忔杩涜涓氬姟鏂规璁捐銆佹灦鏋勪紭鍖栥€佸姛鑳藉紑鍙戙€侀棶棰樹慨澶嶆垨浠ｇ爜鏀瑰姩鏃讹紝閮藉彲浠ユ柊澧炰竴鏉¤褰曘€傝褰曡绠€娲侊紝浣嗗繀椤昏兘鏀拺闈㈣瘯鏃惰В閲娾€滀负浠€涔堣繖涔堣璁°€佹湁浠€涔堟敹鐩娿€佸拰鍏朵粬鏂规鐩告瘮濡備綍鍙栬垗鈥濄€?

### 2026-07-08 11:30 - 杞﹂櫓 Agent 鎰忓浘璇嗗埆鏂规璁捐

**鑳屾櫙**
- 闇€姹傦細杞﹂櫓 agent 闇€瑕佹敮鎸佸畬鍠勪俊鎭苟缁戝畾杞﹁締銆佹姤浠枫€佹姤浠峰畬鎴愬悗鍙戦€佷笅鍗曢摼鎺ャ€佹煡璇繚鍗曪紱鍥犳鍦ㄦ嬁鍒扮敤鎴锋彁绀鸿瘝鍚庨渶瑕佸厛鍋氭剰鍥捐瘑鍒€?
- 娑夊強鑼冨洿锛歚services/agent/agent_core/intents.py`銆乣services/agent/agent_core/react_agent.py`銆乣services/agent/agent_core/tools.py`銆?

**璁捐鍐崇瓥**
- 鏈€缁堟柟妗堬細閲囩敤鈥滆鍒欏揩閫熼€氶亾 + LLM 缁撴瀯鍖栧垎绫?+ 浼氳瘽鐘舵€佹牎楠?+ 妲戒綅椹卞姩婢勬竻鈥濈殑娣峰悎鎰忓浘璇嗗埆鏂规銆?
- 涓轰粈涔堣繖鏍疯璁★細杞﹂櫓瀵硅瘽涓嶆槸鍗曡疆鏂囨湰鍒嗙被銆傚悓涓€鍙ヨ瘽鍦ㄤ笉鍚屼細璇濈姸鎬佷笅鍚箟涓嶅悓锛屼緥濡傜敤鎴峰彧琛ュ厖 VIN銆佽溅涓诲拰璇佷欢鍙锋椂锛屾枃鏈笂鍍忊€滆ˉ鍏呰祫鏂欌€濓紝浣嗗鏋滃綋鍓嶈繕鏈畬鎴愮粦杞︼紝灏卞簲璇ヨ繘鍏ョ粦杞︽祦绋嬶紱鐢ㄦ埛璇粹€滃彂閾炬帴鈥濇椂锛屼篃蹇呴』鍏堢‘璁ゅ凡鏈夋垚鍔熸姤浠枫€?

**鎺ㄨ崘鍒嗗眰**
- 绗竴灞傦細棰勫鐞嗗拰妲戒綅鎶藉彇锛岃瘑鍒溅鐗屻€乂IN銆佽溅涓汇€佽瘉浠跺彿銆佹姤浠锋柟妗堛€佹姤浠风紪鍙风瓑銆?
- 绗簩灞傦細瑙勫垯蹇€熼€氶亾锛岃鐩栭珮缃俊鍏抽敭璇嶅拰鏄庣‘涓氬姟琛ㄨ揪銆?
- 绗笁灞傦細LLM 缁撴瀯鍖栧垎绫伙紝澶勭悊妯＄硦琛ㄨ揪銆佸鏍峰寲鑷劧璇█鍜屼綆缃俊鏍锋湰銆?
- 绗洓灞傦細浼氳瘽鐘舵€佹牎楠岋紝鏍规嵁宸茬粦瀹氳溅杈嗐€佸凡鎶ヤ环銆佺己澶卞瓧娈点€佷笂娆″け璐ュ師鍥犵瓑鍐冲畾鏈€缁堣妭鐐瑰拰宸ュ叿銆?

**鎰忓浘涓庡姩浣滄槧灏?*
- `bind_vehicle`锛氱己杞︾墝鎴?VIN 鏃惰拷闂紱瀛楁榻愬叏鍚庤皟鐢ㄧ粦杞﹀伐鍏枫€?
- `quote`锛氳溅杈嗗拰鎶曚繚浜鸿祫鏂欓綈鍏ㄥ悗璋冪敤鎶ヤ环宸ュ叿锛涚己璧勬枡鍒欒ˉ妲姐€?
- `send_order_link`锛氬繀椤诲凡鏈?`quote_status=success` 鎴?`quote_id`锛屽惁鍒欏厛寮曞鎶ヤ环銆?
- `query_policy`锛氭牴鎹溅鐗屻€佽瘉浠跺彿銆佷繚鍗曞彿鎴栬鍗曞彿鏌ヨ淇濆崟銆?
- `ocr`锛氳瘑鍒浘鐗囧苟鍥炲～杞︾墝銆乂IN銆佽溅涓荤瓑妲戒綅銆?
- `clarify`锛氫綆缃俊銆佸鎰忓浘鍐茬獊鎴栦笟鍔″墠缃潯浠朵笉瓒虫椂婢勬竻銆?

**濂藉**
- 楂橀鏄庣‘琛ㄨ揪璧拌鍒欙紝閫熷害蹇€佹垚鏈綆銆佸彲瑙ｉ噴銆?
- 妯＄硦琛ㄨ揪浜ょ粰 LLM锛屾彁楂樿嚜鐒惰瑷€瑕嗙洊鑳藉姏銆?
- 鐘舵€佹牎楠屽彲浠ラ伩鍏嶉敊璇笟鍔″姩浣滐紝渚嬪娌℃湁鎶ヤ环鎴愬姛灏卞垱寤轰笅鍗曢摼鎺ャ€?
- 鏀寔澶氳疆瀵硅瘽锛岀敤鎴疯ˉ鍏呯己澶卞瓧娈垫椂涓嶉渶瑕侀噸澶嶈鏄庡師濮嬫剰鍥俱€?
- 杈撳嚭閾捐矾鍙В閲婏細鍘熷鎰忓浘銆佺疆淇″害銆佺己澶辨Ы浣嶃€侀€変腑鑺傜偣銆佸伐鍏疯皟鐢ㄩ兘鑳藉湪闈㈣瘯涓娓呮銆?

**澶囬€夋柟妗堝姣?*
- 绾鍒?鍏抽敭璇嶏細渚垮疁銆佸彲鎺с€佹槗璋冭瘯锛屼絾瀵瑰悓涔夎〃杈俱€佷腑鑻辨枃娣峰悎銆佷笂涓嬫枃鍥炲寰堣剢寮便€?
- 绾?LLM 鍒嗙被锛氱伒娲伙紝浣嗘垚鏈洿楂樸€佸欢杩熸洿澶с€佺ǔ瀹氭€ц緝寮憋紝鑰屼笖浠嶇劧闇€瑕佷笟鍔″墠缃潯浠朵繚鎶ゃ€?
- 瑙勫垯 + LLM 浣嗕笉鐪嬬姸鎬侊細鍒嗙被鑳藉姏鎻愬崌锛屼絾浠嶅彲鑳藉湪缂哄皯鎶ヤ环鎴栬祫鏂欐椂璋冪敤閿欒宸ュ叿銆?
- 瑙勫垯 + LLM + 鐘舵€佹牎楠岋細澶嶆潅搴︾暐楂橈紝浣嗘渶绗﹀悎 agent 宸ヤ綔娴佸拰杞﹂櫓涓氬姟绾︽潫銆?

**椋庨櫓涓庣紦瑙?*
- 椋庨櫓锛氱敤鎴疯鈥滅户缁€濃€滃彲浠モ€濃€滃彂鍚р€濈瓑鐭彞鏃讹紝娌℃湁涓婁笅鏂囦細璇垽銆?
  - 缂撹В锛氬垎绫昏緭鍏ヤ腑鍔犲叆涓婁竴鑺傜偣銆佷笂涓€鎰忓浘銆佸凡鐭ユЫ浣嶃€佺己澶辨Ы浣嶃€佹渶杩戜竴娆″伐鍏风粨鏋溿€?
- 椋庨櫓锛氬叧閿瘝瑙勫垯杩囨嫙鍚?demo 璇枡銆?
  - 缂撹В锛氳鍒欏彧鍋氶珮绮惧害蹇€熼€氶亾锛屼綆缃俊鏍锋湰浜ょ粰 LLM銆?
- 椋庨櫓锛歀LM 杈撳嚭闈炴硶鎰忓浘鎴栨牸寮忛敊璇€?
  - 缂撹В锛氫娇鐢?JSON schema 鍜屾灇涓炬牎楠岋紝闈炴硶杈撳嚭鍥為€€鍒版緞娓呫€?
- 椋庨櫓锛氱敤鎴蜂竴鍙ヨ瘽鍖呭惈澶氫釜鎰忓浘锛屼緥濡傗€滅粦瀹岃溅鍚庡府鎴戞姤浠封€濄€?
  - 缂撹В锛氭敮鎸佷富鎰忓浘鍔犲緟鍔炴剰鍥撅紝鎴栧湪妲戒綅鎶藉彇鍚庢媶鎴愬皬浠诲姟闃熷垪銆?

**楠岃瘉**
- 鎵ц锛氫娇鐢ㄥ綋鍓?`classify_intent` 瀵圭画淇濄€佽ˉ鍏呰溅杈嗕俊鎭€佹姤浠枫€佸彂閫佹姇淇濋摼鎺ャ€佹煡璇繚鍗曘€丱CR 绛夋牱渚嬪仛楠岃瘉銆?
- 缁撴灉锛氬綋鍓嶅叧閿瘝鏂规鑳借鐩栦富 demo 璺緞锛屼絾涔熸毚闇插嚭蹇呴』寮曞叆鐘舵€佹劅鐭ワ細鍙湁 VIN銆佽溅涓汇€佽瘉浠跺彿鐨勬秷鎭細琚瘑鍒负 `bind_vehicle`锛岃繖涓垽鏂彧鏈夊湪鈥滃綋鍓嶅皻鏈粦杞︹€濈殑鐘舵€佷笅鎵嶆纭€?

**闈㈣瘯瀹樺彲鑳介棶**
- 闂細涓轰粈涔堜笉鐩存帴鐢?LLM 鍋氭剰鍥惧垎绫伙紵
  - 绛旓細鎰忓浘鍒嗙被鍙槸涓氬姟鍐崇瓥鐨勪竴閮ㄥ垎銆傝溅闄╂祦绋嬭繕闇€瑕佸墠缃潯浠躲€佹Ы浣嶅畬鏁存€с€佺疆淇″害闃堝€煎拰鍙拷韪€с€侺LM 鍙互鐞嗚В璇█锛屼絾涓嶈兘鏇夸唬涓氬姟 guardrail銆?
- 闂細濡備綍鍖哄垎鎶ヤ环鍜岀粦杞︼紵
  - 绛旓細鍏堟娊妲藉苟鏌ョ湅鐘舵€併€傚鏋滆溅杈嗘湭缁戝畾涓旇溅鐗?VIN 涓嶅畬鏁达紝灏辫繘鍏ョ粦杞︽垨婢勬竻锛涘鏋滆溅杈嗗拰鎶曚繚璧勬枡瀹屾暣锛屼笖鐢ㄦ埛琛ㄨ揪浠锋牸銆佺画淇濄€佹柟妗堣瘔姹傦紝灏辫繘鍏ユ姤浠枫€?
- 闂細鍙戦€佷笅鍗曢摼鎺ヤ负浠€涔堟槸鐙珛鎰忓浘锛?
  - 绛旓細瀹冩槸鎶ヤ环鎴愬姛鍚庣殑涓氬姟鍔ㄤ綔锛屾湁鏄庣‘鍓嶇疆鏉′欢銆傚崟鐙缓鎰忓浘鍙互娓呮櫚鏍￠獙 `quote_id`銆佹姤浠风姸鎬佸拰鎵夸繚鍏徃銆?
- 闂細缃俊搴﹀浣曞畾涔夛紵
  - 绛旓細涓嶆槸鍗曠函妯″瀷姒傜巼锛岃€屾槸瑙勫垯鍛戒腑寮哄害銆丩LM 缃俊搴︺€佺姸鎬佷竴鑷存€с€佹Ы浣嶅畬鏁存€х殑缁煎悎缁撴灉銆?

**闈㈣瘯瀹樺彲鑳借拷闂?*
- 闂細濡備綍璇勪及鎰忓浘璇嗗埆鏁堟灉锛?
  - 绛旓細寤鸿鏍囨敞鏍锋湰闆嗭紝瑕嗙洊鏄庣‘鎰忓浘銆佹ā绯婅拷闂€佽ˉ妲藉洖澶嶃€佷腑鑻辨枃娣峰悎銆佸鎰忓浘銆佹棤鍏宠緭鍏ョ瓑锛涙寚鏍囧寘鎷噯纭巼銆佹緞娓呯巼銆侀敊璇伐鍏疯皟鐢ㄧ巼鍜屽杞畬鎴愮巼銆?
- 闂細濡傛灉鎰忓浘璇嗗埆閿欎簡鎬庝箞鎭㈠锛?
  - 绛旓細浣庣疆淇℃椂鍏堟緞娓咃紱宸ュ叿璋冪敤鍓嶅仛涓氬姟鏍￠獙锛涗繚鐣欏彲瑙ｉ噴 trace锛涘厑璁哥敤鎴疯嚜鐒剁籂姝ｏ紝渚嬪鈥滀笉鏄煡淇濆崟锛屾垜鏄鎶ヤ环鈥濄€?
- 闂細瀹冨拰 ReAct 鎬庝箞缁撳悎锛?  - 绛旓細鎰忓浘璇嗗埆鏄?ReAct 鐨勭涓€姝ヨ瀵熷埌鑺傜偣鏄犲皠锛屽悗缁敱 ReAct 鍒ゆ柇琛ユЫ杩樻槸璋冪敤宸ュ叿锛屽苟鎶?Thought銆丄ction銆丱bservation 璁板綍涓嬫潵渚夸簬璋冭瘯鍜岄潰璇曡В閲娿€?
### 2026-07-12 - 杞﹂櫓鐭ヨ瘑搴撶洰褰曢鏋惰璁?
**璇勫浜?*

- Reviewer: independent subagent `Kuhn`锛涘疄鐜板墠瀹屾垚鐙珛璇勫銆?
**娑夊強鑼冨洿**

- `knowledge-base/` 鐩綍楠ㄦ灦涓庣洰褰曡鏄庛€?- 鎶ヤ环瑙勫垯銆佷骇鍝侀渶姹傘€佷繚鍙稿瓧娈点€佸け璐ュ師鍥犮€丗AQ 鍜屾姤浠锋柟妗堟ā鏉裤€?- schema銆佹潵婧愭竻鍗曘€佹枃妗ｆ牱渚嬩笌鍙啀鐢熶骇鐗╄竟鐣屻€?
**璁捐鍐崇瓥**

- 涓€绾х洰褰曟寜鐭ヨ瘑绫诲瀷鍒掑垎锛屾姤浠疯鍒欍€佷骇鍝侀渶姹傘€佷繚鍙稿瓧娈靛拰澶辫触鍘熷洜鍐嶅尯鍒?`common/` 涓?`carriers/`銆?- 澧炲姞 `faq/` 鍜?`plan-templates/`锛屽垎鍒壙杞借溅闄╅棶绛斿強鎶ヤ环鏂规鐭ヨ瘑銆?- 澧炲姞 `schema/`銆乣manifests/`銆乣examples/`锛屼负 metadata 鏍￠獙銆佹潵婧愯拷韪拰鏂囨。瑙勮寖棰勭暀浣嶇疆銆?- 鍘熷璧勬枡杩涘叆 `raw/`锛涘垏鐗囩瓑鍙啀鐢熶腑闂翠骇鐗╄繘鍏?`generated/`锛屼笉涓庣煡璇嗘簮娣峰悎銆?- 淇濆徃鐩綍鍚庣画浣跨敤绋冲畾浠ｇ爜锛涗笟鍔＄被鍨嬨€佷繚鍙搞€佸瓧娈靛悕銆佺増鏈拰鐢熸晥鏈熶粛浠ユ樉寮?metadata 涓哄噯锛屼笉浠庤矾寰勯殣寮忔帹鏂€?
**涓轰粈涔堣繖鏍疯璁″強鏀剁泭**

- 鍥涚被鏍稿績鐩綍涓庢棦瀹氱煡璇嗘潵婧愪竴鑷达紝缁存姢杈圭晫娓呮櫚锛屽悓涓€瑙勫垯鍙緵鍙傛暟濉啓銆侀棶绛斿拰鏂规鐢熸垚澶嶇敤銆?- `common/carriers` 鑳借〃杈鹃€氱敤瑙勫垯涓庝繚鍙稿樊寮傦紝鍑忓皯澶嶅埗鍜岃法淇濆徃璇彫鍥炪€?- 鐭ヨ瘑婧愪笌娲剧敓鏁版嵁鍒嗙锛屼究浜庨噸鏂板垏鐗囥€佹洿鎹?BGE-M3 妯″瀷鍙婇噸寤?Milvus 绱㈠紩銆?- schema 鍜屾潵婧愭竻鍗曞彲鍦ㄥ叆搴撳墠鍙戠幇 metadata 缂哄け锛屽苟鏀寔鐗堟湰瀹¤鍜岃繃鏈熺煡璇嗘不鐞嗐€?
**澶囬€夋柟妗?*

- 鎸?Agent 浣跨敤鍦烘櫙鍒嗙洰褰曪細妫€绱㈣矾鐢辩洿瑙傦紝浣嗗悓涓€瑙勫垯浼氬湪鍙傛暟濉啓銆侀棶绛斿拰鏂规鐢熸垚涔嬮棿閲嶅锛屽鏄撶増鏈紓绉汇€?- 鎸変繚鍙镐綔涓轰竴绾х洰褰曪細淇濆徃闅旂鐩磋锛屼絾鍏叡瑙勫垯鏄撳鍒讹紝璺ㄤ繚鍙稿瓧娈垫不鐞嗗洶闅俱€?- 浣跨敤鍗曚竴 JSONL銆佹暟鎹簱鎴?CMS锛氱粨鏋勫寲娌荤悊鑳藉姏鏇村己锛屼絾褰撳墠 demo 闃舵浼氬鍔犲熀纭€璁炬柦鍜岀淮鎶ゆ垚鏈紝Git review 浣撻獙涔熻緝寮便€?
**椋庨櫓涓庣紦瑙?*

- 璺緞涓嶈兘鏇夸唬 metadata锛氬悗缁负鏂囨。澧炲姞 front matter schema锛岃嚦灏戞牎楠?`business_type`銆乣carrier`銆乣field_name`銆乣source`銆佺増鏈拰鐢熸晥鏈熴€?- 閫氱敤瑙勫垯鍙兘涓庝繚鍙歌鍒欏啿绐侊細妫€绱㈡椂鎸囧畾淇濆徃鐨勬湁鏁堣鍒欎紭鍏堬紝骞跺鍔犲啿绐佹娴嬨€?- 澶辫触妗堜緥鍙兘鍖呭惈涓汉淇℃伅锛氬彧娌夋穩鑴辨晱銆佸綊涓€鍖栧悗鐨勯敊璇爜銆佸師鍥犮€佸叧鑱斿瓧娈靛拰淇寤鸿銆?- `generated/` 鍙兘琚褰撲綔鐭ヨ瘑婧愶細鍚庣画鍏ュ簱娴佺▼浠呮壂鎻忓凡閰嶇疆鐨勬簮鐩綍锛屽苟灏嗘淳鐢熷唴瀹硅涓哄彲閲嶅缓鏁版嵁銆?
**楠岃瘉**

- 浣跨敤 `rg --files knowledge-base` 妫€鏌ョ洰褰曞崰浣嶆枃浠跺拰璇存槑鏂囨。鍧囧凡鍒涘缓銆?- 浣跨敤 `git diff --check` 妫€鏌ヨˉ涓佹棤绌虹櫧瀛楃閿欒銆?- 鏈鍙缓绔嬬洰褰曪紝涓嶉獙璇?BGE-M3銆丮ilvus 鍏ュ簱銆?00锝?00 token 鍒囩墖鍜屽彫鍥炴晥鏋溿€?
**闈㈣瘯瀹樺彲鑳介棶**

- 闂細涓轰粈涔堟寜鐭ヨ瘑绫诲瀷鑰屼笉鏄?Agent 浣跨敤鍦烘櫙缁勭粐锛?  - 绛旓細鍚屼竴瑙勫垯閫氬父鏈嶅姟浜庡弬鏁板～鍐欍€侀棶绛斿拰鏂规鐢熸垚锛屾寜鐭ヨ瘑绫诲瀷缁存姢鍙噺灏戦噸澶嶏紝浣跨敤鍦烘櫙閫氳繃 metadata 鍜屾绱㈣矾鐢辫〃杈俱€?- 闂細涓轰粈涔?metadata 涓嶈兘鍙粠璺緞鎺ㄥ锛?  - 绛旓細璺緞鐢ㄤ簬浜虹被瀵艰埅锛屾樉寮?metadata 鎵嶆槸鍙牎楠屻€佸彲杩佺Щ鍜屽彲瀹¤鐨勬暟鎹绾︺€?- 闂細涓轰粈涔堣鍖哄垎鐭ヨ瘑婧愬拰鍒囩墖浜х墿锛?  - 绛旓細鍒囩墖鍜屽悜閲忓彲鐢辩煡璇嗘簮閲嶅缓锛屽垎绂诲悗鍙互瀹夊叏璋冩暣鍒囩墖绛栫暐鍜?embedding 妯″瀷銆?
**鍙兘杩介棶**

- metadata schema 濡備綍鍏煎涓€娈靛唴瀹规秹鍙婂涓瓧娈碉紵
- 閫氱敤瑙勫垯鍜屼繚鍙歌鍒欏啿绐佹椂濡備綍纭畾浼樺厛绾э紵
- 濡備綍闃叉鍒犻櫎婧愭枃妗ｅ悗 Milvus 閬楃暀鏃?chunk锛?- 濡備綍楠岃瘉 300锝?00 token 鏄綋鍓嶆暟鎹笂鐨勬渶浼樺尯闂达紵
- HNSW 鐨?`M`銆乣efConstruction` 鍜屽湪绾?`ef` 濡備綍鍘嬫祴閫夊瀷锛?
**鐙珛璇勫缁撹**

- 鐙珛璇勫璁や负璇ョ粨鏋勯€傚悎褰撳墠 demo 闃舵锛涘叧閿害鏉熸槸鍚庣画蹇呴』琛ラ綈鏄惧紡 metadata銆佹晱鎰熶俊鎭劚鏁忋€佺増鏈笌鐢熸晥鏈熸不鐞嗭紝浠ュ強娲剧敓鍚戦噺鐨勫箓绛夋洿鏂板拰澶辨晥娓呯悊銆?

### 2026-07-12 - 产品需求知识文档设计

**评审人**

- Reviewer: independent subagent `Sartre`；实现前已启动只读评审，并已吸收“通用总纲 + 结构化方案模板 + 保司专属补充”的建议。

**涉及范围**

- `knowledge-base/product-requirements/common/car-insurance-product-requirements.md`
- `knowledge-base/product-requirements/common/product-plan-templates.initial.json`
- `knowledge-base/product-requirements/carriers/wbmk1000000/product-requirements.md`

**设计决策**

- 第二部分产品需求承接第一部分报价规则：报价规则回答“怎么填参数”，产品需求回答“为什么这样推荐、适合谁、不能承诺什么”。
- 通用产品需求放在 `common`，WBMK 搭售产品边界放在 `carriers/wbmk1000000`，避免保司差异污染通用知识。
- 方案模板同时维护 Markdown 解释和 JSON 结构，Markdown 用于 RAG/问答，JSON 用于后续 tool filling。

**收益**

- Agent 能把“便宜一点、常规买法、新能源新车、不要车损、三者 500 万”等自然语言映射到方案模板。
- 能回答险种大概保什么、不保什么，并避免“最划算、一定赔”等绝对话术。
- WBMK 搭售失败可按产品语言解释，不再只暴露字段不匹配。

**备选方案**

- 单一总纲文档：实现最快，但保司扩展后会膨胀。
- 按产品拆文档：召回更精准，但方案推荐需要跨 chunk 聚合。
- 当前混合方案：保留总纲可读性，同时用 JSON 固化方案模板，适合 demo 到工程化过渡。

**风险与缓解**

- 风险：`DEMO_*` 编码被误传生产接口。缓解：文档和 JSON 均明确其为占位码。
- 风险：公开资料与真实保司条款不一致。缓解：文档声明真实承保和产品代码以保司返回为准。
- 风险：搭售不可用被误认为主报价失败。缓解：WBMK 产品需求单独说明主报价和搭售状态拆分。

**验证**

- `product-plan-templates.initial.json` 使用 UTF-8 解析成功，方案模板数量为 6。
- 检查产品需求目录，已包含通用 Markdown、通用 JSON 模板、WBMK 专属产品需求。
- 使用 `rg` 检查产品需求文档未命中样例车牌、VIN、证件号、姓名、发动机号。
- 使用 `git diff --check` 检查无空白错误。

**面试官可能问**

- 问：为什么产品需求不直接写接口字段？
  - 答：接口字段属于报价规则，产品需求更关注用户风险、保障选择和解释边界，两者分层后 RAG 召回更清晰。
- 问：为什么同时维护 Markdown 和 JSON？
  - 答：Markdown 支撑问答和解释，JSON 支撑确定性方案生成，减少 LLM 从长文里猜方案。
- 问：WBMK 为什么单独拆？
  - 答：搭售产品、计划和座位限制是保司差异，拆到 carrier metadata 后可以精准过滤召回。

**可能追问**

- 新能源专属条款如何接入？
- 产品方案模板如何和真实保司产品代码映射？
- 如何验证 Agent 的方案推荐没有过度承诺？
- RAG 召回到多个方案时如何排序？

**独立评审结论**

- 独立评审认为“通用产品需求 + 结构化方案模板 + 保司专属补充”适合当前阶段；关键风险是占位码误用、公开资料与真实条款不一致、搭售失败误判主报价失败。本次已在文档中加入占位码声明、知识边界和 WBMK 专属解释规则。

### 2026-07-12 - Agent 报价工具输入输出对齐

**评审人**

- Reviewer: independent subagent `McClintock`；实现前已启动只读评审，并吸收结构化 quote request、过期检查、trace 脱敏和状态字段补齐建议。

**涉及范围**

- `services/agent/agent_core/tools.py`
- `services/agent/agent_core/react_agent.py`

**设计决策**

- Agent 在调用 `quote` 工具前，将平铺槽位组装为 nested quote request；工具返回脱敏后的 carrier response 字符串和 state summary。
- 报价成功后补齐 `quote_no`、`quote_total_premium`、`quote_expired_time`、`risk_summary`、`tax_summary`、`ext_sale_status`、`underwriting_status`、`order_link_status`。
- 发下单链接前检查报价是否过期；过期时要求重新报价。
- trace 中展示工具参数时做车牌、VIN、证件号、姓名、发动机号脱敏。

**收益**

- 工具输入输出与知识库字段约定一致，后续 MCP 对接更容易替换。
- 报价成功、搭售不可用、下单未开始可以拆状态处理，避免把主报价成功误解释为所有附加项成功。
- trace 更适合调试，不直接暴露关键个人信息。

**备选方案**

- 保持平铺 slots：实现简单，但与接口文档不一致，后续 MCP 适配成本高。
- 直接存完整原始响应：调试方便，但敏感信息风险高。
- 当前方案：工具内部构造和保存脱敏响应，兼顾 demo 可运行与后续接口替换。

**风险与缓解**

- 风险：当前 nested request 仍是 demo 构造。缓解：保留清晰字段边界，真实接口接入时替换构造层。
- 风险：报价过期逻辑依赖 `quote_expired_time` 格式。缓解：解析失败时按过期处理。
- 风险：脱敏正则误伤业务文本。缓解：车牌正则限定省份简称，减少车型名误匹配。

**验证**

- 使用 bundled Python 执行 `py_compile` 通过。
- 工具级 quote 调用返回 `quote_status=success`、`quote_total_premium=1310`、`ext_sale_status=unavailable`。
- Agent 两轮流程完成绑车后报价，trace 中工具参数展示为脱敏值。
- 使用样例过期时间触发发链接拦截，提示先重新报价。
- `git diff --check` 通过。

**面试官可能问**

- 问：为什么要在 Agent 层构造 nested request？
  - 答：这样可以让本地工具、MCP 工具和知识库字段使用同一种契约，后续替换真实保司接口时不需要重写对话层。
- 问：为什么 carrier response 要脱敏保存？
  - 答：调试需要保留结构，但知识库、trace 和失败案例不能保存真实车牌、VIN、证件号等敏感信息。

**可能追问**

- 如何把当前 demo quote request 替换成真实 MCP 调用？
- 如何对 trace 脱敏做单元测试？
- 报价过期时间如何处理时区和保司格式差异？

**独立评审结论**

- 独立评审指出输入形状、状态字段、过期检查和脱敏边界是主要风险；本次已补齐对应代码和验证。

### 2026-07-12 - FAQ 知识库文档结构设计

**评审人**

- Reviewer: independent subagent `Linnaeus`；实现前已启动只读评审，并吸收“一条 FAQ 一个 chunk、metadata 强化、回答边界和 PII 扫描”的建议。

**涉及范围**

- `knowledge-base/faq/car-insurance-faq.md`
- `knowledge-base/faq/car-insurance-faq.initial.jsonl`

**设计决策**

- FAQ 使用 Markdown + JSONL 双格式：Markdown 便于人工维护和 RAG 阅读，JSONL 便于后续结构化入库、校验和批量切片。
- 一条 FAQ 对应一个语义 chunk，metadata 显式记录 category、carrier、field_name、related_tool、priority、sensitivity、pii_policy 和 fallback_action。
- WBMK 搭售相关 FAQ 使用 `carrier=WBMK1000000`，与通用 FAQ 分开召回。

**收益**

- 支撑买险咨询、补参解释、报价解释、搭售解释、失败恢复、下单与隐私安全等高频问题。
- 通过 metadata 将用户问法回链到报价规则、产品需求、保司返回字段和失败恢复规则。
- FAQ 中明确回答边界，降低过度承诺和 PII 暴露风险。

**备选方案**

- 只写 Markdown：维护简单，但结构化校验和入库不方便。
- 只写 JSONL：适合入库，但人工审阅和业务协作不友好。
- 当前双格式：维护成本略高，但兼顾人工审阅和机器处理。

**风险与缓解**

- 风险：公开资料不是最终承保依据。缓解：FAQ 明确真实承保以保司返回、正式条款和业务接口为准。
- 风险：FAQ 与规则文档漂移。缓解：metadata 使用 `source_docs` 回链源文档。
- 风险：PII 出现在示例问答。缓解：FAQ 示例不使用真实车牌、VIN、身份证、手机号，验证时做敏感样例扫描。

**验证**

- Markdown FAQ 共 48 条问题。
- JSONL 共 48 行，ID 唯一，必填 metadata 无缺失。
- WBMK 专属 FAQ 共 2 条，使用 `carrier=WBMK1000000`。
- 敏感样例字段扫描未命中。
- `git diff --check` 通过。

**面试官可能问**

- 问：为什么 FAQ 还要 JSONL？
  - 答：Markdown 给人看，JSONL 给入库和校验流程用，能提前发现 metadata 缺失和分类错误。
- 问：如何避免 FAQ 和规则文档冲突？
  - 答：FAQ 不重复复杂规则，只回答高频问题，并通过 `source_docs` 回链规则来源。

**可能追问**

- FAQ 如何做 golden question 召回测试？
- FAQ 更新后如何触发 Milvus 旧 chunk 失效？
- 保司专属 FAQ 与通用 FAQ 同时召回时如何排序？

**独立评审结论**

- 独立评审认为 FAQ 应作为面向用户的问答层，重点压缩前三部分规则并维护回答边界。本次已按分类、metadata、PII 和 RAG 切片建议完成初稿。

### 2026-07-12 - BGE-M3 与 Milvus 知识库入库链路

**评审人**

- Reviewer: independent subagent `Hooke`；实现前已启动只读评审，并吸收 `validate-only`、metadata filter 字段、collection schema 校验和在线检索入口建议。

**涉及范围**

- `services/rag/ingest.py`
- `services/rag/search.py`
- `README.md`
- `knowledge-base/README.md`
- `.gitignore`

**设计决策**

- 将 `services/rag/ingest.py` 从提示型脚手架升级为可运行 CLI：扫描知识库、解析 Markdown front matter / JSON / JSONL、切成目标 300 至 500 token 的语义片段、生成 chunk id、做 metadata 校验和 PII 形态扫描。
- 默认 `--validate-only` 和 dry-run 不加载模型、不连接 Milvus；只有 `--write` 时才用 `sentence-transformers` 加载 `BAAI/bge-m3` 并 upsert 到 Milvus。
- Milvus collection 使用 HNSW，默认 `M=16`、`efConstruction=200`，检索脚本使用在线 `ef=64`，并按 `business_type`、`carrier`、`field_name` 过滤。
- 将 `priority`、`scenario`、`related_tool`、`risk_code`、`kind_code`、`normalized_failure_code`、`effective_from` 提升为 Milvus 独立字段，避免核心过滤条件只藏在 `metadata_json`。
- `knowledge-base/generated/` 作为可再生中间产物加入 `.gitignore`，不作为知识源提交。

**为什么这样设计**

- 当前阶段需要先保证知识库入库链路可验证，再接入 Agent；dry-run 能在没有模型下载和 Milvus 服务时验证切片、metadata 和敏感信息风险。
- HNSW 参数先采用中等默认值，适合 demo 数据量和在线低延迟检索，后续可用召回率、P95 延迟和 top-k 命中率压测调整。
- 明确 metadata filter 字段可以让报价参数补全、买险问答、保司字段解释和失败恢复在同一个 collection 中共存，但仍能按业务场景精准召回。

**收益**

- 102 个 chunk 可从现有 11 个知识文档稳定生成，chunk id 幂等，适合重复 upsert。
- 0 个超过 500 token 的片段，长内容被拆分；短 FAQ 保留语义原子性，低于 300 token 时只统计不强行拼接。
- 0 个 metadata 缺失和 0 个 PII 警告，说明当前知识源满足入库前基本治理要求。
- `search.py` 提供最小在线检索闭环，后续可以接入报价工具，把原来的 `retrieval=milvus_hnsw_top_k_8` 标记替换为真实召回结果。

**备选方案**

- 直接在 Agent 工具中读取 Markdown：实现最快，但无法使用向量召回、metadata 过滤和 HNSW 延迟控制。
- 每类知识一个 Milvus collection：隔离更强，但查询需要跨 collection 聚合，demo 阶段复杂度较高。
- 使用数据库/CMS 做知识源：治理能力更强，但会引入额外系统；当前 Markdown/JSONL 更适合 Git review 和快速迭代。

**风险与缓解**

- 风险：当前 token 统计是正则近似，不是 BGE-M3 tokenizer。缓解：报告中显式统计短片段和超长片段，后续可接入 tokenizer 校准。
- 风险：已有 Milvus collection schema 可能与新字段不一致。缓解：连接已存在 collection 时校验字段和向量维度，不一致时提示重建或换 collection。
- 风险：短 FAQ 低于 300 token 可能影响向量语义密度。缓解：保留 FAQ 的原子问答边界，检索时通过 metadata 和 top-k 弥补。
- 风险：当前未实际下载 BGE-M3 和写入 Milvus。缓解：代码路径已准备 `--write`，但最终入库需要在 Milvus 和模型环境可用时执行。

**验证**

- `python -m py_compile services/rag/ingest.py services/rag/search.py` 通过。
- `python services/rag/ingest.py --validate-only`：扫描 11 个文档，生成 102 个 chunk，`oversized_chunks=0`、`missing_metadata=0`、`pii_warnings=0`。
- `python services/rag/ingest.py --output knowledge-base/generated/chunks.jsonl`：成功生成可检查 JSONL；该目录已加入 `.gitignore`。
- 已安装并启动 Docker Desktop，使用项目 `docker-compose.yml` 拉起 Redis、etcd、MinIO、Milvus 和 Attu；Milvus 端口 `19530` 已就绪。
- 已执行真实 `python services/rag/ingest.py --write`：`BAAI/bge-m3` 成功加载，102 个 chunk 的 embedding 已生成并 upsert 到 Milvus collection `insurance_knowledge_chunks`。
- 已执行 `python services/rag/search.py "三者险买多少合适" --carrier WBMK1000000 --field-name kindItemList.sumAmount --top-k 3`：成功召回 FAQ Q012，score 约 `0.769`，metadata 过滤生效。

**面试官可能问**

- 问：为什么不把所有 chunk 都强制做到 300 至 500 token？
  - 答：超过 500 会影响召回精度和模型上下文成本，所以必须拆；但 FAQ 和字段解释天然较短，硬拼不相关内容会降低语义纯度，因此短片段允许存在并在报告中统计。
- 问：为什么 HNSW 选 `M=16`、`efConstruction=200`、`ef=64`？
  - 答：这是召回和延迟的中等起点，适合 demo 数据量；后续用 golden query 评估 top-k 命中率和 P95 延迟，再调大 `ef` 或 `M`。
- 问：为什么 metadata 要做独立字段？
  - 答：Milvus filter 需要高频字段可直接过滤，`metadata_json` 适合审计和补充信息，但不适合作为在线检索的主要过滤载体。

**可能追问**

- 如何做 RAG 召回效果评估？
- 如何处理知识文档删除后的 Milvus 旧 chunk？
- collection schema 变更时是自动迁移还是重建？
- 如何把检索结果接入 ReAct 的报价工具和失败恢复？

**独立评审结论**

- 独立评审认为当前仓库已具备最小入库雏形，优先应补强 validate-only、metadata filter 字段、schema 校验和在线 search。本次已完成这些改动；真实 `--write` 已完成 Milvus 写入，并通过 `search.py` 验证召回。剩余工作是把 `search.py` 结果接入 Agent 报价工具。

### 2026-07-12 - Milvus TopK 与 BGE Reranker 两阶段检索

**评审人**

- Reviewer: independent subagent `Hooke`；实现前完成只读评审，采纳“reranker 负责精排、关键业务约束仍需 Agent 硬守门”的建议。

**涉及范围**

- `services/rag/retriever.py`、`services/rag/search.py`
- `services/agent/agent_core/react_agent.py`、`services/agent/agent_core/tools.py`
- `knowledge-base/quote-rules/common/quote-request-initial-rules.md`
- `tests/test_retrieval_constraints.py`、`.env.example`、`README.md`

**设计决策与原因**

- 使用 BGE-M3 + Milvus HNSW 召回 Top 20，再以 `BAAI/bge-reranker-v2-m3` cross-encoder 重排并保留 Top 5，最后由 ReAct agent 结合会话 state 判断字段约束、展示口径和是否调用工具。
- 对“交强险调高”设置确定性硬约束：交强险额度不是用户自由调整的商业险保额，必须澄清是否想提高三者险；确认前禁止写入默认方案和调用 quote。
- RAG 或 reranker 异常时保留硬约束降级，避免模型服务故障绕过关键业务边界。

**收益与备选方案**

- 两阶段检索兼顾 Milvus 的低延迟和 cross-encoder 的排序精度，并保留 source、向量分数和 rerank 分数用于审计。
- 只用 Milvus TopK 延迟更低，但相似险种表达容易误排；完全交给 LLM 判断链路更短，但成本、稳定性和可解释性较弱；纯规则引擎最稳定，但保司差异和知识扩展成本高。

**风险与缓解**

- reranker 增加首次加载和在线延迟：限制候选为 20、输出为 5，生产环境应常驻模型并增加缓存。
- 粗召回漏掉正确规则时 reranker 无法补救：关键 badcase 写入高优先级规则，并用回放集持续评估 TopK 命中率和首位命中率。
- Agent 过度相信模型分数：关键字段约束使用确定性守门，检索证据只作为决策依据之一。

**验证**

- `py_compile` 通过；4 个约束测试通过，包括 Agent 对“交强险调高”只追问且不调用 quote。
- 重新执行真实 `ingest.py --write`：11 个文档生成并 upsert 102 个 chunk，超长、metadata 缺失和 PII 警告均为 0。
- 真实查询“交强险调高”：Milvus 粗召回正确规则的向量分数约 `0.7391`；rerank 后该规则位于首位，分数约 `0.9835`，第二名约 `0.2062`。
- 当前只验证了关键 badcase，尚不能据此声称完整回放集达到 TopK 90%+ 或首位命中率提升约 15%；这些数值作为后续完整回放集验收指标。

**面试官可能问与追问**

- 问：为什么 Milvus 后还需要 reranker？答：向量召回负责高召回和速度，cross-encoder 更擅长区分“交强险调高”和“三者险调高”这类词面接近但动作不同的表达。
- 问：为什么还需要 Agent 硬约束？答：检索与排序都可能失败，报价关键边界不能只依赖概率模型。
- 追问：如何批量构建 badcase 回放集并计算 Recall@K、Hit@1、MRR 和 P95 延迟？
- 追问：reranker 不可用时如何监控降级比例，并防止过期 common/carrier 规则冲突？

**独立评审结论**

- 评审认为两阶段 RAG 适合报价规则、产品需求、保司字段和失败原因的混合知识库；最重要的补充是把“澄清优先、禁止默认报价”放在 ReAct 决策层，而不是仅依赖 rerank 分数。本次实现已落实该建议。

### 2026-07-12 - 报价工具前置校验与失败恢复分支

**评审人**

- Reviewer: independent subagent `Hooke`；实现前完成只读评审，采纳“Agent 负责理解，工具层作为真实保司调用前最后一道确定性防线”的建议。

**涉及范围**

- `services/agent/agent_core/quote_validation.py`
- `services/agent/agent_core/tools.py`、`react_agent.py`
- `tests/test_quote_validation.py`、`tests/fixtures/missing_field_badcases.jsonl`
- `knowledge-base/quote-rules/common/quote-flow-and-failure-rules.md`、`README.md`

**最终设计决策与原因**

- 在 quote 工具入口统一运行 `QuotePrecheck`，按险种、保额、车船税、证件、OCR 待确认字段的顺序校验；阻断结果使用结构化状态，不进入保司调用。
- OCR 车辆字段阈值为 `0.90`、证件字段为 `0.95`；姓名和证件号属于敏感字段，即使高置信也必须确认。候选值确认前不写入正式报价槽位。
- 失败分为 `need_user_input`、`need_user_confirm`、`auto_repairable`、`retryable_failed`、`manual_fallback` 和 `guide_to_order`；系统异常最多重试一次，耗尽后转人工，报价成功后引导投保。

**收益与备选方案**

- 工具层校验不依赖 LLM 或 RAG 是否正确，能阻止错误方案进入真实保司接口，并通过 reason code、failed fields、confirm fields 和 next action 支持可审计恢复。
- 只在 Agent 层校验更灵活但缺少最终保护；只依赖保司报错实现最少但体验差；独立规则引擎可配置性最好，但当前 demo 引入 DSL、发布和治理成本过高。

**风险与缓解**

- 规则与知识库漂移：precheck reason code 与知识文档统一，并由固定回放集覆盖。
- OCR 过度追问：只对阻断报价字段、低置信字段和敏感字段强制确认。
- 证件格式正确不代表身份真实：precheck 只承担格式与确认，真实性仍交给实名或保司接口。
- 高 Recall 可能靠过度追问获得：后续同时记录 Precision；本次固定集只验证必需字段 Recall。

**验证**

- `py_compile` 通过，完整单元测试 10 项通过。
- 缺失字段回放集包含 10 条 badcase、13 个标注字段，正确命中 13 个，Recall=`100%`，超过 90% 验收目标。
- OCR 低置信 VIN 和高置信但未确认的证件号均被阻断；用户手工车船税被拒绝；非法三者险保额进入方案修正。
- `QUOTE_SYSTEM_RETRYABLE` 首次进入一次重试，重试耗尽进入 `transfer_manual`；成功报价写入 `guide_to_order`。

**面试官可能问与追问**

- 问：为什么校验放在工具层？答：Agent 和 RAG 是概率决策，真实业务调用前需要确定性防线。
- 问：为什么 OCR 高置信证件仍需确认？答：敏感身份字段一旦错误会造成错绑和隐私风险，置信度不能替代用户确认。
- 问：Recall 如何定义？答：正确追问的必需字段数除以标注集中应追问字段总数；同时需要 Precision 防止过度追问。
- 追问：多保司规则如何配置化？如何做证件真实性校验？如何监控人工降级率和重试成功率？

**独立评审结论**

- 评审认为重点不是增加零散条件，而是建立稳定的 quote precheck 业务关口。本次实现将 ReAct 的灵活决策与保险报价的确定性边界分层，并覆盖追问、确认、修正、重试、人工和投保引导。

### 2026-07-12 - OpenTelemetry 六节点观测与 badcase 验收

**评审人**

- Reviewer: independent subagent `Chandrasekhar`；实现前完成只读评审，采纳 OTel Collector 解耦、低基数标签、暖机 SLO 和业务分支覆盖率独立计算的建议。

**涉及范围与决策**

- `observability.py` 为意图识别、Milvus、rerank、tool、OCR 校验、报价返回建立标准 span 和 Histogram/Counter，端到端 `retrieval_rerank` 作为 300ms SLO 边界。
- 业务代码通过 OTLP 上报 Collector，再由 Prometheus 抓取并由 Grafana 预置看板展示；Collector 不可用时不得阻断报价。
- 标签只使用 node、outcome、tool_name、business_type、document_type 等受控枚举，禁止 session、query、VIN、证件号、quote_id 和异常原文。
- badcase 分为缺字段 Recall 与失败承接业务分支覆盖率两套指标；后者覆盖补参、确认、修正、重试、人工和投保引导。

**收益、备选与风险**

- 收益：跨 Python/后续 Go MCP 使用统一标准，可从看板 p95 下钻到 Milvus 或 rerank 节点，并观察报价恢复漏斗。
- 备选：直接 `prometheus_client` 更简单但跨语言和 trace 关联较弱；只用自动插桩无法表达六类业务语义；当前选择自动基础埋点加手工业务 span。
- 风险：模型冷启动污染 SLO，故暖机后再统计；高基数标签会拖垮 Prometheus，故采用 allowlist；Windows bind mount 导致 Grafana SQLite 锁，已改用 Docker named volume。

**验证**

- OpenTelemetry Python SDK 与 OTLP exporter 已安装；Collector、Prometheus、Grafana 均真实启动。
- Collector 已接收 3 个烟测 span；`/metrics` 可查询 intent、tool、OCR 的 calls 和 duration，Grafana `/api/health` 返回 database=`ok`、version=`12.0.2`。
- 11 项单元测试通过；失败承接回放集 6 类分支命中 6 类，业务分支覆盖率=`100%`，超过 90% 目标。
- 已提供暖机 benchmark 脚本。当前 Windows CPU 实测：无暖机单次约 `56.7s`；1 次暖机后的单次约 `16.5s`，因此 `retrieval+rerank p95<=300ms` 明确未达标。BGE reranker CPU 推理是主要瓶颈，生产验收需使用 GPU、模型常驻、量化/ONNX 或更小候选集，并在固定硬件上执行至少 500 次查询。

**面试官问题与追问**

- 问：为什么通过 Collector 而不是服务直写 Prometheus？答：统一跨语言协议、批量导出和后端替换，并避免业务代码绑定监控实现。
- 问：300ms 边界包含什么？答：暖机后的 query embedding、Milvus search、结果转换和 rerank，不包含模型冷启动但需单独报告冷启动。
- 问：为什么缺字段 Recall 100% 不等于承接覆盖 90%？答：一个衡量字段识别，另一个衡量失败后的动作分支，标注空间不同。
- 追问：如何用 GPU、量化、候选数和批处理优化 p95？如何用 Tempo/exemplar 定位尖峰？

**独立评审结论**

- 评审认可“OTel 标准链路 + 六个手工业务边界 + 固定回放集”的设计，并强调性能目标必须由暖机真实压测证明。本次已完成观测闭环和覆盖率验收，对尚未完成的 300ms 性能验收保持明确边界。
