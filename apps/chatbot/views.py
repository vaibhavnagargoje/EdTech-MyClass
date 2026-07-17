import json

from django.http import JsonResponse
from django.views.decorators.http import require_POST


def get_reply(message):
    question = message.lower()

    if any(term in question for term in ('beginner', 'start', 'new', 'experience')):
        return 'You can start from the programming foundations path. It focuses on logic, practice, and small projects before moving into a specialized area.'
    if any(term in question for term in ('course', 'class', 'learn', 'python', 'javascript', 'web', 'dsa')):
        return 'You can explore the available coding classes from the Courses page. Tell me whether you are a beginner or what you want to build, and I can suggest a starting direction.'
    if any(term in question for term in ('price', 'pricing', 'fee', 'cost', 'payment', 'pay')):
        return 'Course pricing is shown on each course card. For a question about payment or enrollment, send a message through the enquiry form and the team will reply by email.'
    if any(term in question for term in ('schedule', 'timing', 'live', 'batch', 'recorded')):
        return 'Class format and access details are listed with each course. Use the enquiry form below if you need help choosing between live and recorded learning.'
    if any(term in question for term in ('login', 'account', 'access', 'technical', 'problem')):
        return 'For account access or a technical issue, describe what happened in the enquiry form. Include the email you used so the team can investigate it.'
    if any(term in question for term in ('contact', 'advisor', 'help', 'support', 'talk')):
        return 'Use the enquiry form on this page to share your question. The MyClass team will reply by email with the right next step.'

    return 'I can help with courses, learning paths, schedules, pricing, and account questions. Ask about one of those topics, or send the team a message using the enquiry form below.'


@require_POST
def reply(request):
    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'error': 'Please send a valid message.'}, status=400)

    message = str(payload.get('message', '')).strip()
    if not message:
        return JsonResponse({'error': 'Please enter a question.'}, status=400)
    if len(message) > 500:
        return JsonResponse({'error': 'Please keep your question under 500 characters.'}, status=400)

    return JsonResponse({'reply': get_reply(message)})