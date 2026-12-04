# 소개 영상 — 「위험물 관리 법률」: Studio 에서 만들고 Platform 에서 쓴다

`out/ontologic-위험물-관리-법률.mp4` (5분 54초, 나레이션 안치윤 · 자막 포함) · `out/captions.srt` · `out/chapters.txt`

법령 본문 19종(`~/hoseo/법규`)만으로 온톨로지를 만들고, 스캔한 인허가증을 올리면 적용 법규가 매핑되는 앱까지 — Ontologic Studio(데스크톱 앱)에서
Ontologic Platform(웹)까지 한 흐름. 시나리오는 `scenario.md`, 촬영 규칙은 `RECORDING.md`. 화면은 전부 실제 실행을 찍은 것이다.

| 장면 | 화면 | 촬영 폴더 (`capture/`) |
|---|---|---|
| S01 · S02 · S16 · S21 | 타이틀 · 챕터 · 엔딩 카드 | (그림 — `build_video.py`) |
| S03 | 프로젝트 생성 | `studio-setup-S03` |
| S04 · S06 · S07 | 법령 19종 등록 · 골든 퀘스천 4개 · 구축(실제 58분 12초) | `studio-build` |
| S07B · S08 | 구축 마무리(말로 방향 잡기 → 검수) · 결과와 발행 | `studio-build-finish` |
| S09 | 질의 — 법률·시행령·시행규칙을 가로지르는 답(60초) | `studio-use` |
| S11 · S12 · S13 | Agent 「법규 매핑 에이전트」 · 앱 프롬프트 · 앱 생성(223초) | `studio-app` |
| S14 | 앱 확인 — 완공검사합격확인증 스캔본 → 조문 12개(92초) | `studio-app-S14-S15` |
| S15 | Platform 으로 발행 (s2) | `studio-app-S15` |
| S17 · S19 · S20 | Platform: 가져오기·활성화 · 질의(92초) · 앱에 다른 인허가증(77초) | `platform-S17` · `-S19` · `-S20` |

## 다시 만들기

```bash
cd demo/hazmat-law
# 촬영 — Xvfb(1920×1080) 안에서 데스크톱 앱(Electron)·Chromium 을 띄워 화면 전체를 찍는다 (lib.js · run.sh)
DEMO_USER_DATA=<Studio 데이터 폴더> bash run.sh rec-studio-setup.js --only=S03
DEMO_USER_DATA=<폴더> bash run.sh rec-studio-build.js            # 구축은 실제로 한 시간쯤 걸린다
DEMO_USER_DATA=<폴더> bash run.sh rec-studio-build-finish.js     # 이번 촬영에서만 필요했다(아래)
DEMO_USER_DATA=<폴더> bash run.sh rec-studio-use.js
DEMO_USER_DATA=<폴더> bash run.sh rec-studio-app.js               # --only=S14,S15 등
bash run.sh rec-platform.js --only=S17                           # Platform 주소·로그인은 스크립트 머리 참조
python3 toframes.py <촬영 폴더 이름…>                             # raw.mp4 → 프레임
# 나레이션 → 음성 → 합성
python3 tts.py --env-file ~/.config/ontological-demo/elevenlabs-anchiyun.env   # narration.json → narration/*.mp3
python3 build_video.py                                            # 장면 길이 = 나레이션 길이, 기다림은 빨리 보기 배지
```

- 인허가증 스캔본(사용자 제공, 가나다㈜로 가린 것)은 `example/permits/*.png`. `_rehearsal/` 은 받기 전에 만든 가상 문서다(영상에 없음).
- Xvfb 에 이모지 글꼴이 없어 아이콘이 빈 네모로 찍힌다 → `fonts/`(Noto Color Emoji, `run.sh` 가 `FONTCONFIG_FILE` 로 준다. PC 설정은 바꾸지 않는다).
- 촬영에 쓴 데이터 폴더와 단계별 복사본: `~/.local/share/ontological-demo/hazmat-law/` (`studio.final` = 발행까지 끝난 상태).

## 이 촬영에서 있었던 일 (영상의 숫자를 읽을 때)

- **구축 58분 12초**는 구축 에이전트의 첫 턴이다. 그 턴은 API 과부하(`claude-code exited with 1`)로 끝났고 10분 뒤 VM 이 꺼졌다. 녹화는 `recover_mp4.py` 로 되살렸고
  (moov 없는 mp4 → 같은 설정 파일의 SPS·PPS), 구축은 같은 대화에서 「의무 추출은 여기까지만 하고, 골든 퀘스천 검수와 구축 보고로 마무리해 줘」로 이었다(S07B, 4분 34초).
  나레이션의 「한 시간 남짓」은 이 둘을 합친 값이다.
- 구축 중 한 번, 구축 에이전트가 자기 자신을 기다리는 대기 명령(`pgrep -f` 가 제 명령줄에 걸림)에 15분 멈춰 있어 그 대기 명령만 끝냈다.
- 품질 점검이 만든 잘못된 SAME_AS 1,599건은 촬영 뒤 구축 에이전트에게 지우게 했다(S08 의 발행 답 화면은 지우기 전). 원인과 고침: HANDOVER 「동일 개체 판정」.
- S09 는 답의 표 셋까지만 쓴다. 그 뒤 「근거와 한계」 문단에는 「의미 검색이 임베딩 오류로 실패해…」가 있다 — 이 데이터 폴더에 임베딩 제공자가 설정돼 있지 않다.
- S15 는 한 번 다시 찍어 발행 순번이 s2 다(Storage 에 s1 도 있다 — Platform 은 s2 를 고르면 s1 도 받아 체인을 맞춘다).
- Platform 장면은 촬영용 시험 인스턴스(:29180, 운영과 같은 코드·같은 로그인, `OGP_LLM_KEY_REQUIRED=off`)에서 찍었다. 운영(:29080)에는 같은 발행본을 가져와 활성화해 두었다(`o-43d6a4` — LLM 키는 넣지 않았다).
