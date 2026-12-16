# AI 디자인 앱

AI 티를 줄인 디자인을 만드는 앱. 파일은 `index.html` 하나다.

## 쓰는 순서
1. Kaggle 에서 `1_AI만들기.ipynb` 를 돌린다. 계획 AI 가 Hugging Face 에 저장된다. (한 번만)
2. `2_AI돌리기.ipynb` 를 돌린다. Cloudflare 링크가 출력된다.
3. 앱을 열고 설정에 링크를 붙여넣는다.
4. 요청을 쓰고 만들기를 누른다.

링크는 Firebase `ai_design/server_link` 에도 적힌다. 설정의 "Firebase에서 링크 가져오기"로 불러온다.

## 저장
Firebase Realtime Database 의 `ai_design/` 아래에만 쓴다.
규칙이 막혀 있으면 `ai_design` 경로의 읽기·쓰기를 열어 준다.

## 배포
GitHub Pages(Settings > Pages > main / root) 나 Vercel 에 그대로 올린다.
