// Two UI languages for the home screen: Korean when the browser asks for it, English otherwise.
const ko = /^ko\b/i.test((typeof navigator !== 'undefined' && navigator.language) || '')
const KO = {
  'What can I do for you?': '무엇을 도와드릴까요?',
  'Assign a task or type / for more': '작업을 할당하거나 /를 입력하여 더 많은 옵션을 확인하세요',
  'Cloud': '클라우드', 'Choose project': '프로젝트 선택',
  'Create slides': '슬라이드 제작', 'Build a website': '웹사이트 구축', 'More': '더보기',
  'Research a topic': '주제 조사', 'Make a video': '비디오 제작',
  'Connect model': '모델 연결', 'Suggest a task': '작업 제안', 'Menu': '메뉴',
  'Upgrade': '업그레이드', 'Account recovery': '계정 복구', 'Dismiss': '닫기', 'Plugins & skills': '플러그인 및 스킬', 'Automations': '자동화', 'New': '새로운',
  'Enable Computer Use in Manus': 'Manus에서 Computer Use 활성화',
  'Get 2,500 credits': '2,500 크레딧 획득', 'For every friend you invite': '초대하는 친구마다', 'Filter': '필터',
  'New task': '새 작업', 'Library': '라이브러리', 'My agent': '내 Manus', 'Computer': '컴퓨터',
  'Explore': '탐색', 'Websites': '웹사이트', 'Slides': '슬라이드', 'Video': '비디오',
  'Projects': '프로젝트', 'New project': '새 프로젝트', 'Tasks': '작업', 'No tasks yet': '아직 작업이 없습니다',
  'Search': '검색', 'Close menu': '메뉴 닫기', 'Settings': '설정', 'Notifications': '알림', 'Use anywhere': '어디서나 사용',
  'Fast': '빠름', 'Balanced': '균형', 'Deep': '심층',
  'Short plan, no self-check': '일상적인 작업에 적합한 가벼운 에이전트.',
  'Plan, act, verify once': '대부분의 작업을 처리할 수 있는 다재다능한 에이전트입니다.',
  'Reviews the plan, verifies twice, model thinks': '복잡한 작업을 위해 설계된 고성능 에이전트입니다.',
  'Your own model': '내 모델', 'Run the agent on your own model API key.': '직접 준비한 모델 API 키로 Manus를 구동하세요.',
  'Watch the agent work on its computer': '에이전트의 컴퓨터 화면을 실시간으로 보기',
  'Run on your own model key': '내 모델 API 키로 실행하기',
  'Share a task as a replay link': '작업을 리플레이 링크로 공유하기',
  'Make slides from a prompt': '프롬프트로 슬라이드 만들기',
  'Pick how deeply the agent thinks': '에이전트의 사고 깊이 선택하기',
  'Add attachment': '첨부 추가', 'Connectors': '커넥터', 'Voice chat': '음성 대화', 'Microphone': '마이크', 'Send': '보내기',
  'Build a website for ': '다음 웹사이트를 만들어 줘: ', 'Create a slide deck about ': '다음 주제로 슬라이드를 만들어 줘: ',
  'Research and summarise ': '다음 주제를 조사하고 요약해 줘: ', 'Make a short video about ': '다음 주제로 짧은 비디오를 만들어 줘: ',
}
export const isKo = ko
export const t = s => (ko && KO[s]) || s
