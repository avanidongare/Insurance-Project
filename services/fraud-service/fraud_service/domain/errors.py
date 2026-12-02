from insurance_shared.errors import Conflict, NotFound


class AssessmentNotFound(NotFound):
    error_type = "assessment_not_found"

    def __init__(self) -> None:
        super().__init__("No fraud assessment exists for this claim.")


class ReviewAlreadyCompleted(Conflict):
    error_type = "review_already_completed"

    def __init__(self) -> None:
        super().__init__("This assessment version has already been reviewed.")
