"""Inspect a region of one owner-authorized CCTV image."""
import json
import subprocess
import tempfile

from . import reference, vision

SOURCES = ('attached', 'check', 'reference')
REGION_KEYS = ('x', 'y', 'w', 'h')
QUESTION_LIMIT = 300
ANSWER_LIMIT = 1500
MIN_FRACTION = 0.02
MIN_PIXELS = 16

SCHEMA = {
    'name': 'cctv_zoom',
    'description': '사장이 사진의 한 부분을 자세히 보라고 하거나, 작은 근거(흩날리는 불꽃 등)를 확인해야 할 때 쓴다. '
                   '판독만 하고 저장·판정 기록은 하지 않는다.',
    'parameters': {
        'type': 'object',
        'properties': {
            'source': {'type': 'string', 'enum': list(SOURCES)},
            'image_path': {'type': 'string', 'description': '첨부 사진이 여러 장일 때 선택한 사진 경로'},
            'id': {'type': 'string', 'description': '판독할 참고 사진의 ID'},
            'region': {
                'type': 'object',
                'description': '사진 전체 기준의 왼쪽·위쪽 위치와 너비·높이 비율. 생략하면 전체 사진',
                'properties': {
                    key: {'type': 'number', 'minimum': MIN_FRACTION if key in ('w', 'h') else 0, 'maximum': 1}
                    for key in REGION_KEYS
                },
                'required': list(REGION_KEYS),
                'additionalProperties': False,
            },
            'question': {'type': 'string', 'minLength': 1, 'maxLength': QUESTION_LIMIT,
                         'description': '사진에서 확인할 사장의 질문 원문'},
        },
        'required': ['source', 'question'],
        'additionalProperties': False,
    },
}

MESSAGES = {
    'CCTV_REFERENCE_OWNER_CHAT_REQUIRED': '소유자 대화에서만 사진을 판독할 수 있어요.',
    'CCTV_REFERENCE_ROOM_REQUIRED': '고객 응대 방이나 소유자와 직원의 대화에서 요청해 주세요.',
    'CCTV_REFERENCE_OWNER_MESSAGE_UNVERIFIED': '이 대화의 최신 소유자 글을 확인하지 못했어요.',
    'CCTV_REFERENCE_CHECK_REQUIRED': '이 대화에서 cctv_now로 지금 화면을 다시 확인해 주세요.',
    'CCTV_REFERENCE_POLICY_INVALID': '지시서의 cctv_watch.enabled와 teach_check_minutes를 확인해 주세요.',
    'CCTV_REFERENCE_UNKNOWN': '판독할 수 있는 참고 사진 ID를 확인해 주세요.',
    'CCTV_REFERENCE_IMAGE_INVALID': '선택한 파일을 사진으로 읽을 수 없어요.',
    'CCTV_ZOOM_ARGUMENTS_INVALID': '사진 출처와 1~300자의 질문을 확인해 주세요.',
    'CCTV_ZOOM_REGION_INVALID': '사진 안에서 가로·세로가 각각 2% 및 16픽셀 이상인 영역을 지정해 주세요.',
    'CCTV_ZOOM_MODEL_FAILED': '사진 판독 모델에서 답을 받지 못했어요.',
}


def _error(code):
    return json.dumps({'ok': False, 'error': code, 'message': MESSAGES.get(code) or reference.HINTS[code]},
                      ensure_ascii=False)


def _region(value):
    if (not isinstance(value, dict) or set(value) != set(REGION_KEYS)
            or any(type(value[key]) not in (int, float) or not 0 <= value[key] <= 1 for key in REGION_KEYS)):
        raise ValueError('CCTV_ZOOM_REGION_INVALID')
    x, y, w, h = (value[key] for key in REGION_KEYS)
    if w < MIN_FRACTION or h < MIN_FRACTION or x + w > 1 or y + h > 1:
        raise ValueError('CCTV_ZOOM_REGION_INVALID')
    return x, y, w, h


def _crop_box(path, region):
    try:
        width, height = vision._size(path, subprocess.run)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError('CCTV_REFERENCE_IMAGE_INVALID') from error

    x, y, w, h = region
    cut_w, cut_h = round(w * width), round(h * height)
    if min(cut_w, cut_h) < MIN_PIXELS:
        raise ValueError('CCTV_ZOOM_REGION_INVALID')
    # Independently rounded offsets and lengths can exceed an image edge by one pixel.
    left, top = min(round(x * width), width - cut_w), min(round(y * height), height - cut_h)
    box = {'x': left / width, 'y': top / height, 'w': cut_w / width, 'h': cut_h / height}
    return box, [left, top, cut_w, cut_h]


def _image(home, args, source, authority, session_id):
    if source == 'check':
        return reference._checked_image(home)[0]
    if source == 'reference':
        return reference._stored_image(home, args.get('id'))
    try:
        owner = authority.owner_message(session_id)
    except (ValueError, OSError) as error:
        raise ValueError('CCTV_REFERENCE_OWNER_MESSAGE_UNVERIFIED') from error
    return reference._image(home, args.get('image_path'), owner)


def handle(home, args, *, session_id=None, authority=None, ask=None, **_):
    authority = authority or reference.Authority(home)
    try:
        refusal = authority.room_problem()
    except (OSError, ValueError):
        return _error('CCTV_REFERENCE_ROOM_REQUIRED')
    if refusal:
        return _error(refusal)

    source, question = args.get('source'), args.get('question')
    if source not in SOURCES or not isinstance(question, str) or not question.strip() or len(question) > QUESTION_LIMIT:
        return _error('CCTV_ZOOM_ARGUMENTS_INVALID')
    try:
        region = _region(args['region']) if 'region' in args else None
        original = _image(home, args, source, authority, session_id)
        box, pixels = _crop_box(original, region) if region is not None else (None, None)
    except ValueError as error:
        code = str(error)
        return _error(code if code in MESSAGES or code in reference.HINTS else 'CCTV_REFERENCE_IMAGE_INVALID')
    except (KeyError, OSError, RuntimeError, TypeError):
        return _error('CCTV_REFERENCE_IMAGE_INVALID')

    with tempfile.TemporaryDirectory(prefix='cctv-zoom-') as directory:
        try:
            picture, _ = vision.crop(original, box, None, directory, 'zoom')
        except (OSError, subprocess.TimeoutExpired):
            return _error('CCTV_REFERENCE_IMAGE_INVALID')

        try:
            inspect_image = ask if ask is not None else vision.model_caller()
            answer = inspect_image('사진에서 보이는 근거로 사장의 질문에 답하세요.\n' + question, [('확인할 사진', picture)])
        except Exception:
            return _error('CCTV_ZOOM_MODEL_FAILED')

    answer = answer[:ANSWER_LIMIT] if isinstance(answer, str) else ''
    if not answer.strip():
        return _error('CCTV_ZOOM_MODEL_FAILED')
    return json.dumps({'ok': True, 'answer': answer, 'source': source, 'region_px': pixels}, ensure_ascii=False)
