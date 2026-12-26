"""Question map views."""

from collections import defaultdict

from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render

from ..models import Question, QuestionRelationship, StartingQuestion
from .user_views import get_user_color

def question_map(request):
    question_id = request.GET.get('question_id', None)
    # Başlangıç soruları
    starting_question_ids = StartingQuestion.objects.values_list('question_id', flat=True)
    # Haritada görünmesi gereken sorular:
    # 1. Başlangıç soruları
    # 2. En az bir parent'ı olan sorular (alt sorular)
    # 3. En az bir subquestion'ı olan sorular (üst sorular)
    questions = Question.objects.filter(
        Q(id__in=starting_question_ids) |
        Q(parent_questions__isnull=False) |
        Q(subquestions__isnull=False)
    ).distinct()

    nodes = {}
    links = []
    question_text_to_ids = defaultdict(list)

    # Build nodes dictionary keyed by question_text
    for question in questions:
        key = question.question_text
        question_text_to_ids[key].append(question.id)
        if key not in nodes:
            associated_users = list(question.users.all())
            user_ids = [user.id for user in associated_users]
            node = {
                "id": f"q{hash(key)}",  # Unique ID based on question_text
                "label": question.question_text,
                "users": user_ids,
                "size": 20 + 10 * (len(user_ids) - 1),
                "color": '',
                "question_id": question.id,  # Store a valid question ID
                "question_ids": [question.id],  # List of question IDs with same text
            }
            # Assign color based on user IDs
            if len(user_ids) == 1:
                node["color"] = get_user_color(user_ids[0])
            elif len(user_ids) > 1:
                node["color"] = '#CCCCCC'  # Grey for multiple users
            else:
                node["color"] = '#000000'  # Black if no user
            nodes[key] = node
        else:
            # Merge user IDs and update size
            existing_node = nodes[key]
            new_user_ids = [user.id for user in question.users.all()]
            combined_user_ids = list(set(existing_node["users"] + new_user_ids))
            existing_node["users"] = combined_user_ids
            existing_node["size"] = 20 + 5 * (len(combined_user_ids) - 1)
            existing_node["question_ids"].append(question.id)
            # Update color
            if len(combined_user_ids) == 1:
                existing_node["color"] = get_user_color(combined_user_ids[0])
            elif len(combined_user_ids) > 1:
                existing_node["color"] = '#CCCCCC'
            else:
                existing_node["color"] = '#000000'

    # Build links using question_text as keys
    link_set = set()
    for question in questions:
        source_key = question.question_text
        for subquestion in question.subquestions.all():
            target_key = subquestion.question_text
            if target_key in nodes:
                link_id = (nodes[source_key]["id"], nodes[target_key]["id"])
                if link_id not in link_set:
                    links.append({
                        "source": nodes[source_key]["id"],
                        "target": nodes[target_key]["id"]
                    })
                    link_set.add(link_id)

    question_nodes = {
        "nodes": list(nodes.values()),
        "links": links
    }
    return render(request, 'core/question_map.html', {
        'question_nodes': question_nodes,
        'focus_question_id': question_id,
    })


def map_data_view(request):
    user_ids = request.GET.getlist('user_id')
    filter_param = request.GET.get('filter')
    hashtag_name = request.GET.get('hashtag')

    # Haritada görünmesi gereken sorular:
    # 1. Başlangıç soruları
    # 2. En az bir parent'ı olan sorular (QuestionRelationship'te child olarak)
    # 3. En az bir child'ı olan sorular (QuestionRelationship'te parent olarak)
    starting_question_ids = StartingQuestion.objects.values_list('question_id', flat=True)

    # QuestionRelationship'ten child olan soruları al
    child_question_ids = QuestionRelationship.objects.values_list('child_id', flat=True).distinct()

    # QuestionRelationship'ten parent olan soruları al
    parent_question_ids = QuestionRelationship.objects.values_list('parent_id', flat=True).distinct()

    question_ids = set(starting_question_ids) | set(child_question_ids) | set(parent_question_ids)

    # Sadece bu question'ları çek
    queryset = Question.objects.filter(id__in=question_ids)

    # Filtre uygula
    if filter_param == 'me' and request.user.is_authenticated:
        queryset = queryset.filter(users=request.user)
    elif user_ids:
        queryset = queryset.filter(users__id__in=user_ids).distinct()

    # Hashtag filtresi
    if hashtag_name:
        from core.models import Hashtag
        try:
            hashtag = Hashtag.objects.get(name=hashtag_name)
            # Get all answers that use this hashtag
            answer_ids = hashtag.usages.values_list('answer_id', flat=True)
            # Filter questions that have answers with this hashtag
            queryset = queryset.filter(answers__id__in=answer_ids).distinct()
        except Hashtag.DoesNotExist:
            queryset = queryset.none()

    # Düğümleri oluştur ve JSON olarak döndür
    # user_filter: Eğer user_ids belirtilmişse sadece o kullanıcıların ilişkilerini göster
    filter_user_ids = None
    if filter_param == 'me' and request.user.is_authenticated:
        filter_user_ids = [request.user.id]
    elif user_ids:
        filter_user_ids = [int(uid) for uid in user_ids]

    data = generate_question_nodes(queryset, user_filter=filter_user_ids)
    return JsonResponse(data, safe=False)


def generate_question_nodes(questions, user_filter=None):
    """
    Generate nodes and links for the question map.

    Args:
        questions: QuerySet of questions to include in the map
        user_filter: List of user IDs to filter relationships by (None = show all users' relationships)
    """
    nodes = []
    links = []

    # Prefetch answers to avoid N+1 queries
    questions = questions.prefetch_related(
        'answers__user'
    )

    question_ids = set(q.id for q in questions)

    # Map: question_id -> set(user_id) who linked this question as child or made it a starting question
    link_user_ids_by_question = defaultdict(set)

    # Starting questions -> treat the starter as a linker for that node
    starting_qs = StartingQuestion.objects.filter(question_id__in=question_ids)
    if user_filter:
        starting_qs = starting_qs.filter(user_id__in=user_filter)
    for sq in starting_qs:
        link_user_ids_by_question[sq.question_id].add(sq.user_id)

    # Query QuestionRelationship with user filter
    relationship_query = QuestionRelationship.objects.filter(
        parent_id__in=question_ids,
        child_id__in=question_ids
    ).select_related('parent', 'child', 'user')

    # Apply user filter if specified
    if user_filter:
        relationship_query = relationship_query.filter(user_id__in=user_filter)

    # Linkers are tracked on the child node
    for rel in relationship_query:
        link_user_ids_by_question[rel.child_id].add(rel.user_id)

    # Build nodes first
    for question in questions:
        user_entries = []
        link_user_entries = []

        # Build a lookup dict for answers by user_id
        answers_by_user = {}
        for answer in question.answers.all():
            user_id = answer.user.id
            if user_id not in answers_by_user:
                answers_by_user[user_id] = answer
            elif answer.created_at < answers_by_user[user_id].created_at:
                # Keep the earliest answer
                answers_by_user[user_id] = answer

        link_user_ids = link_user_ids_by_question.get(question.id, set())
        for user_id, answer in answers_by_user.items():
            entry = {
                "id": user_id,
                "username": answer.user.username,
                "answer_id": answer.id,
            }
            user_entries.append(entry)
            if user_id in link_user_ids:
                link_user_entries.append(entry)

        user_ids = [entry["id"] for entry in user_entries]
        linker_ids = list(link_user_ids)

        # Color logic: reflect who linked the node into a chain, not who answered
        if len(linker_ids) == 1:
            node_color = get_user_color(linker_ids[0])
        elif len(linker_ids) > 1:
            node_color = '#CCCCCC'  # Grey for intersections (multiple linkers)
        else:
            node_color = '#87ceeb'  # Sky blue fallback

        node = {
            "id": f"q{question.id}",
            "label": question.question_text,
            "users": user_entries,
            "link_users": link_user_entries,
            "user_ids": user_ids,  # Add user_ids for statistics calculation
            "link_user_ids": linker_ids,
            "size": 20 + max(0, len(linker_ids) - 1),  # Grow only with chain count (unique linkers)
            "color": node_color,
            "question_id": question.id,
            "question_ids": [question.id],
            "slug": question.slug,  # Add slug for navigation
        }
        nodes.append(node)

    # Build links from relationships
    for rel in relationship_query:
        parent_id = f"q{rel.parent_id}"
        child_id = f"q{rel.child_id}"

        links.append({
            "source": parent_id,
            "target": child_id,
            "user_id": rel.user_id,  # Track which user created this link
        })

    return {
        "nodes": nodes,
        "links": links,
    }

