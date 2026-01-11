import streamlit as st
import google.generativeai as genai
from matplotlib.backends.backend_pdf import PdfPages
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
import os
import time
import platform
import re
import json
import warnings

# 경고 무시
warnings.filterwarnings("ignore")

# ==========================================
# [설정] 페이지 구성
# ==========================================
st.set_page_config(page_title="수학 시험지 생성기", page_icon="💯", layout="wide")

# ==========================================
# [핵심 엔진] V38: "다음과 같이" 멘트 삭제 + 군더더기 제거
# ==========================================
def set_korean_font():
    system_name = platform.system()
    if system_name == 'Windows':
        plt.rc('font', family='Malgun Gothic')
    elif system_name == 'Darwin':
        plt.rc('font', family='AppleGothic')
    else:
        plt.rc('font', family='NanumGothic')
    plt.rcParams['axes.unicode_minus'] = False
    plt.rcParams['mathtext.fontset'] = 'cm'

def sanitize_latex(text):
    if not text: return ""
    text = str(text)
    
    # 1. 악성 기호 핀셋 제거
    text = text.replace('(Lf)', '(나)')
    text = text.replace('(Lh)', '(나)')
    text = text.replace('₩', '') 
    text = text.replace('\\$', '$')
    text = text.replace(r'\subseteq', '')
    text = text.replace(r'^{\subseteq}', '')
    
    # 2. 거듭제곱($) 보정
    if '^' in text and '$' not in text:
        text = re.sub(r'([a-zA-Z0-9]+\^[a-zA-Z0-9\+\-]+)', r'$\1$', text)

    # 3. LaTeX 문법 복구
    text = re.sub(r'(?<!\\)\bint\b', r'\\int', text)

    # 4. 반복 문자 삭제
    text = re.sub(r'(.)\1{3,}', '', text)
    
    # 5. 기존 노이즈 제거
    text = re.sub(r'(\d+|[a-zA-Z])[\{\|oO]\d*$', r'\1', text) 
    text = re.sub(r'[\u25cb\u25cf\u25ce]', '', text)
    text = text.replace('7{', '').replace('o|', '')

    # 6. 표준화
    text = re.sub(r'\\(begin|bestart)\s*\{cases\}', '', text) 
    text = re.sub(r'\\(end|finish)\s*\{cases\}', '', text)
    text = text.replace('&', ' ')
    text = text.replace(r'\\', ', ')
    text = text.replace(r'\neqq', r'\neq')  
    text = text.replace(r'\div', '/')       
    text = text.replace(r'\le', r'\leq')    
    text = text.replace(r'\ge', r'\geq')    
    text = text.replace(r'\underline', '')
    text = text.replace(r'\equiv', '=')
    
    return text.strip()

def ensure_math_spacing(text):
    text = re.sub(r'(\d)([a-zA-Z])', r'\1 \2', text)
    text = re.sub(r'([가-힣])(\$)', r'\1 \2', text)
    text = re.sub(r'(\$)([가-힣])', r'\1 \2', text)
    return text

def remove_figure_text(text):
    # [V38] 불필요한 지시어(다음과 같이 등)를 빈칸("")으로 삭제
    text = re.sub(r'(다음|오른쪽|왼쪽|아래|위)\s*(그림|그래프)?\s*(과|와)?\s*같이\s*,?', '', text)
    text = text.replace("그림은", "")
    text = text.replace("그래프는", "")
    text = text.replace("(그림 생략)", "")
    
    # 문장 다듬기 (조사 정리)
    text = text.replace("  ", " ") # 공백 정리
    text = text.strip()
    return text

def clean_option_text(text):
    text = sanitize_latex(text)
    text = re.sub(r'^\d+\.\s+', '', text)
    match = re.match(r'^(\(\d+\)|[①-⑮])\s+(.*)', text)
    if match:
        text = match.group(2)
    
    text = text.strip()
    if not text:
        return "(값 없음)"
    return text

def smart_text_wrap(text, width=58):
    text = remove_figure_text(text)
    text = ensure_math_spacing(text)
    text = sanitize_latex(text)
    
    if "<보기>" in text:
        text = text.replace("<보기>", "\n<보기>\n")
        text = re.sub(r'(ㄱ\.|ㄴ\.|ㄷ\.)', r'\n\1', text) 
    
    lines = []
    current_line = []
    current_length = 0
    tokens = re.split(r'(\$.*?\$|\n)', text)
    
    for token in tokens:
        if not token: continue
        if token == '\n':
            lines.append("".join(current_line))
            current_line = []
            current_length = 0
            continue
        if token.startswith('$') and token.endswith('$'):
            token_len = len(token)
            if current_length + token_len > width and current_length > 0:
                lines.append("".join(current_line))
                current_line = [token]
                current_length = token_len
            else:
                current_line.append(token)
                current_length += token_len
        else:
            words = token.split(' ')
            for word in words:
                if not word: continue
                display_word = word + " "
                word_len = len(display_word)
                if current_length + word_len > width and current_length > 0:
                    lines.append("".join(current_line))
                    current_line = [display_word]
                    current_length = word_len
                else:
                    current_line.append(display_word)
                    current_length += word_len
    if current_line: lines.append("".join(current_line))
    return "\n".join(lines)

def format_options_smart(opt_list):
    if not opt_list: return ""
    max_len = max(len(o) for o in opt_list)
    total_len = sum(len(o) for o in opt_list)
    if total_len < 55: return "    ".join(opt_list)
    elif max_len < 20: 
        line1 = "    ".join(opt_list[:3])
        line2 = "    ".join(opt_list[3:])
        return line1 + "\n" + line2
    else: return "\n".join(opt_list)

def calculate_height_weight(text):
    lines = text.count('\n') + 1
    
    # 특수 블록 가중치
    graph_desc_weight = text.count('[그래프 설명]') * 8
    box_desc_weight = text.count('<보기>') * 5
    
    # 수식 높이 가중치 (V38: 적분 2.5배 유지)
    tall_symbols = text.count(r'\frac') + text.count(r'\sqrt') + text.count(r'\sum')
    int_symbols = text.count(r'\int') 
    
    weighted_lines = lines + (tall_symbols * 0.8) + (int_symbols * 2.5) + graph_desc_weight + box_desc_weight
    return weighted_lines

def upload_to_gemini(path, mime_type="application/pdf"):
    try:
        file = genai.upload_file(path, mime_type=mime_type)
        return file
    except Exception as e:
        st.error(f"파일 업로드 오류: {e}")
        return None

def wait_for_files_active(files):
    for name in (file.name for file in files):
        file = genai.get_file(name)
        while file.state.name == "PROCESSING":
            time.sleep(2)
            file = genai.get_file(name)
        if file.state.name != "ACTIVE":
            raise Exception(f"File {file.name} failed to process")

# ==========================================
# [메인 로직]
# ==========================================
def main():
    with st.sidebar:
        st.header("⚙️ 설정 패널")
        api_key_input = st.text_input("Google API Key 입력", type="password")
        school_name = st.text_input("학교 이름 (시험지 제목용)", value="OO학교")
        target_q_count = st.number_input("생성할 문항 수", value=23, min_value=1, max_value=50)
        st.info("💡 PDF 파일을 업로드하고 '생성 시작'을 누르세요.")

    st.title("💯 AI 수학 유사문항 생성기 (V38)")
    st.markdown("##### 1:1 매칭 + 군더더기 멘트(다음과 같이) 자동 삭제")
    
    uploaded_file = st.file_uploader("시험지 PDF 파일 업로드", type=["pdf"])

    if uploaded_file and api_key_input:
        if st.button("🚀 시험지 생성 시작", type="primary"):
            
            genai.configure(api_key=api_key_input)
            progress_text = "AI가 문제를 정밀 분석 중입니다..."
            my_bar = st.progress(0, text=progress_text)
            status_box = st.empty()

            try:
                temp_filename = "temp_input.pdf"
                with open(temp_filename, "wb") as f:
                    f.write(uploaded_file.getbuffer())
                
                uploaded_gemini_file = upload_to_gemini(temp_filename)
                wait_for_files_active([uploaded_gemini_file])
                
                generation_config = {
                    "temperature": 0.2,
                    "response_mime_type": "application/json",
                }
                model_json = genai.GenerativeModel('gemini-2.0-flash', generation_config=generation_config)
                
                total_questions = target_q_count
                batch_size = 1 
                all_problems = []
                prev_question_topic = "없음 (첫 문제)"
                
                batches = []
                for i in range(1, total_questions + 1, batch_size):
                    start = i
                    end = min(i + batch_size - 1, total_questions)
                    batches.append((start, end))
                
                for idx, (start, end) in enumerate(batches):
                    current_percent = int((idx / len(batches)) * 90)
                    my_bar.progress(current_percent, text=f"문제 생성 중... ({start}번 분석)")
                    
                    # [V38 프롬프트] 서두 생략 지시
                    prompt = r"""
                    이 수학 시험지의 **{start}번** 문제를 찾아서 1:1 유사 문제를 만들어줘.
                    
                    [JSON 데이터 구조]
                    {{
                        "topic": "문제의 핵심 유형 요약",
                        "question": "문제 지문 (수식 포함)",
                        "options": ["값1", "값2", "값3", "값4", "값5"]
                    }}

                    [유형 중복 방지]
                    - 앞 문제({i_prev}번) 유형: '{prev_topic}'
                    - 이번 {start}번 문제는 앞 문제와 겹치지 않게 원본 유형을 정확히 따라가.

                    [작성 규칙]
                    1. **서두 생략:** '다음과 같이', '오른쪽 그림과 같이' 같은 말로 시작하지 마. 바로 수식이나 조건으로 문장을 시작해.
                    2. **그래프 서술:** 그래프는 글(함수식/좌표)로 풀어쓰되, 자연스럽게 문제에 녹여내.
                    3. **수식:** LaTeX($...$) 필수.
                    """.format(start=start, end=end, i_prev=start-1, prev_topic=prev_question_topic)
                    
                    success = False
                    for attempt in range(3):
                        try:
                            response = model_json.generate_content([uploaded_gemini_file, prompt])
                            text_resp = response.text.strip()
                            if text_resp.startswith("```json"): text_resp = text_resp[7:-3]
                            elif text_resp.startswith("```"): text_resp = text_resp[3:-3]
                            
                            if text_resp.startswith("["): 
                                problem_data = json.loads(text_resp)[0]
                            else:
                                problem_data = json.loads(text_resp)
                                
                            if problem_data:
                                all_problems.append(problem_data)
                                prev_question_topic = problem_data.get("topic", "알 수 없음")
                                success = True
                                break
                        except Exception:
                            time.sleep(1)
                    
                    if not success:
                        status_box.warning(f"⚠️ {start}번 생성 실패 (건너뜀)")

                if len(all_problems) > total_questions:
                    all_problems = all_problems[:total_questions]

                my_bar.progress(95, text="PDF 파일을 생성하고 있습니다...")
                output_pdf = "final_exam_result.pdf"
                
                set_korean_font()
                with PdfPages(output_pdf) as pdf:
                    problems_per_page = 2
                    for page_start in range(0, len(all_problems), problems_per_page):
                        fig = plt.figure(figsize=(8.27, 11.69))
                        gs = gridspec.GridSpec(2, 1, figure=fig, hspace=0.3, left=0.1, right=0.9, top=0.9, bottom=0.08)
                        
                        header_title = f"{school_name} 기출 유사문항 (Page {page_start//problems_per_page + 1})"
                        plt.suptitle(header_title, fontsize=14, y=0.96, weight='bold')
                        
                        page_probs = all_problems[page_start : page_start + problems_per_page]
                        for i, prob in enumerate(page_probs):
                            ax = fig.add_subplot(gs[i])
                            q_num = page_start + i + 1
                            q_text = prob.get("question", "문제 없음")
                            
                            wrapped_q = smart_text_wrap(f"{q_num}. {q_text}", width=58)
                            
                            options = prob.get("options", [])
                            opt_list = []
                            if options:
                                for idx, opt in enumerate(options):
                                    clean_opt = clean_option_text(str(opt))
                                    if '$' not in clean_opt and re.search(r'[a-zA-Z0-9]', clean_opt):
                                        clean_opt = f"${clean_opt}$"
                                    opt_list.append(f"({idx+1}) {clean_opt}")
                            
                            formatted_opt = format_options_smart(opt_list)
                            final_text = wrapped_q + "\n\n" + formatted_opt
                            
                            w_lines = calculate_height_weight(final_text)
                            
                            if w_lines > 40: fs, ls = 7, 1.2
                            elif w_lines > 30: fs, ls = 8, 1.35
                            elif w_lines > 24: fs, ls = 9, 1.45
                            elif w_lines > 18: fs, ls = 10, 1.55
                            else: fs, ls = 11, 1.7
                            
                            try:
                                ax.text(0.0, 1.0, final_text, transform=ax.transAxes, fontsize=fs, va='top', linespacing=ls)
                            except:
                                ax.text(0.0, 1.0, final_text.replace('$',''), transform=ax.transAxes, fontsize=fs, va='top')
                            
                            ax.axis('off')
                            sub_ax = inset_axes_box(ax) 

                        line = plt.Line2D([0.1, 0.9], [0.5, 0.5], transform=fig.transFigure, color="lightgray", linewidth=1, linestyle='--')
                        fig.add_artist(line)
                        pdf.savefig(fig)
                        plt.close()

                my_bar.progress(100, text="완료!")
                st.success(f"🎉 총 {len(all_problems)}문항 생성 완료!")
                
                with open(output_pdf, "rb") as f:
                    st.download_button(
                        label="📥 시험지 다운로드 (PDF)",
                        data=f,
                        file_name=f"{school_name}_Similar_Exam_V38.pdf",
                        mime="application/pdf",
                        type="primary"
                    )

            except Exception as e:
                st.error(f"오류 발생: {e}")

    elif uploaded_file and not api_key_input:
        st.warning("👈 왼쪽 사이드바에 API Key를 먼저 입력해주세요.")

def inset_axes_box(ax):
    from mpl_toolkits.axes_grid1.inset_locator import inset_axes
    sub_ax = inset_axes(ax, width="100%", height="25%", loc='lower center', borderpad=0)
    sub_ax.set_xlim(0, 10); sub_ax.set_ylim(0, 10)
    sub_ax.grid(False)
    sub_ax.set_xticks([]); sub_ax.set_yticks([])
    for spine in sub_ax.spines.values(): spine.set_visible(False)
    return sub_ax

if __name__ == "__main__":
    main()